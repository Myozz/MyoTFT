"""Representative *observed* loadouts. Never synthesize stars or item combinations."""
from __future__ import annotations

from collections import Counter
import json
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from service.pipeline import CompositionStore


def normalized_build(raw: str) -> list[dict[str, Any]] | None:
    try:
        units = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(units, list) or not units or len(units) > 40:
        return None
    result = []
    for unit in units:
        if not isinstance(unit, dict) or not isinstance(unit.get('character_id'), str):
            return None
        stars = unit.get('tier')
        if type(stars) is not int or stars not in (1, 2, 3, 4):
            stars = None
        items = unit.get('itemNames')
        if not isinstance(items, list) or len(items) > 3 or any(not isinstance(item, str) or not item or len(item) > 128 for item in items):
            items = None
        result.append({'unit_id': unit['character_id'], 'stars': stars,
                       'items': sorted(items) if items is not None else None})
    result.sort(key=lambda unit: (unit['unit_id'], unit['stars'] or 0, tuple(unit['items'] or [])))
    return result


def attach_builds(store: CompositionStore, rows: list[dict[str, Any]], since: int, now: int) -> None:
    if not rows:
        return
    keys = [(r['patch'], r['queue'], r['set_number'], r['comp']) for r in rows]
    pools: dict[tuple[Any, ...], tuple[Counter[str], Counter[str]]] = {
        key: (Counter(), Counter()) for key in keys}
    with store._connection() as db:
        db.execute('CREATE TEMP TABLE build_keys(patch TEXT,queue INTEGER,set_number INTEGER,comp TEXT)')
        db.executemany('INSERT INTO build_keys VALUES (?,?,?,?)', keys)
        cursor = db.execute('''SELECT b.patch,b.queue,b.set_number,b.comp,b.units,b.placement
            FROM build_keys s JOIN boards b INDEXED BY boards_comp_lookup
              ON b.comp=s.comp AND b.queue=s.queue AND b.set_number IS s.set_number AND b.patch=s.patch
            JOIN matches m ON m.match_id=b.match_id
            WHERE m.played_at_ms>=? AND m.played_at_ms<=?''', (since, now))
        for entry in cursor:
            key = (entry['patch'], entry['queue'], entry['set_number'], entry['comp'])
            units = normalized_build(entry['units'])
            if units is None or [u['unit_id'] for u in units] != json.loads(entry['comp']):
                continue
            signature = json.dumps(units, separators=(',', ':'), sort_keys=True)
            top4, all_boards = pools[key]
            all_boards[signature] += 1
            if entry['placement'] <= 4:
                top4[signature] += 1
    for row, key in zip(rows, keys):
        top4, all_boards = pools[key]
        selected = top4 or all_boards
        if not selected:
            row['build'] = None
            continue
        # Stable tie-break; the entire selected configuration occurred together in a real board.
        signature = min(selected, key=lambda value: (-selected[value], value))
        row['build'] = {'basis': 'top4' if top4 else 'all', 'sample': selected[signature],
                        'pool_sample': sum(selected.values()), 'units': json.loads(signature)}
        alternatives: dict[str, Counter[str]] = {}
        for configuration, frequency in selected.items():
            for unit in json.loads(configuration):
                if unit['items']:
                    alternatives.setdefault(unit['unit_id'], Counter())[json.dumps({'items':unit['items'],'stars':unit['stars']},sort_keys=True)] += frequency
        row['build']['alternatives'] = [{'unit_id':uid,'loadouts':[
            {**json.loads(value),'sample':count} for value,count in counter.most_common(5)]}
            for uid,counter in sorted(alternatives.items())]
