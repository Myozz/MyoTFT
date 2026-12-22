"""Bounded champion statistics from observed final boards, never inferred builds."""
from __future__ import annotations

from collections import Counter, defaultdict
import re
from typing import Any, TYPE_CHECKING

from service.builds import normalized_build

if TYPE_CHECKING:
    from service.pipeline import CompositionStore

MAX_CHAMPIONS = 500


def _pool() -> dict[str, Any]:
    return {'sample': 0, 'matches': set(), 'placement': 0, 'top4': 0, 'wins': 0}


def _observe(pool: dict[str, Any], match: str, placement: int) -> None:
    pool['sample'] += 1
    pool['matches'].add(match)
    pool['placement'] += placement
    pool['top4'] += placement <= 4
    pool['wins'] += placement == 1


def _metrics(pool: dict[str, Any]) -> dict[str, Any]:
    sample = pool['sample']
    return {'sample': sample, 'matches': len(pool['matches']),
            'avg_placement': pool['placement'] / sample,
            'top4_rate': pool['top4'] / sample, 'win_rate': pool['wins'] / sample}


def build_champion_stats(store: CompositionStore, *, since_ms: int, now_ms: int) -> list[dict[str, Any]]:
    """Latest played known ranked cohort, or latest unknown if none is known.

    Boundaries are exact stored set/patch/queue values; no patch relabeling or
    cross-source blending. Counts use board presence, not duplicate unit copies.
    """
    with store._connection() as db:
        cohorts = db.execute('''SELECT b.set_number,b.patch,b.queue,MAX(m.played_at_ms) latest
            FROM boards b JOIN matches m ON m.match_id=b.match_id
            WHERE b.queue=1100 AND m.played_at_ms BETWEEN ? AND ?
            GROUP BY b.set_number,b.patch,b.queue
            ORDER BY latest DESC,b.set_number DESC,b.patch DESC''', (since_ms, now_ms)).fetchall()
        if not cohorts:
            return []
        cohort = next((r for r in cohorts if re.fullmatch(r'\d+\.\d+[a-z]?', r['patch'] or '')), cohorts[0])
        patch = cohort['patch'] if re.fullmatch(r'\d+\.\d+[a-z]?', cohort['patch'] or '') else None
        # Bound champion IDs before collecting match sets and loadout pools.
        ids = db.execute('''SELECT u.value ->> '$.character_id' champion_id,COUNT(DISTINCT b.match_id) support
            FROM boards b JOIN matches m ON m.match_id=b.match_id,
                 json_each(CASE WHEN json_valid(b.units) THEN b.units ELSE '[]' END) u
            WHERE b.set_number IS ? AND b.patch IS ? AND b.queue=?
              AND m.played_at_ms BETWEEN ? AND ? AND u.type='object'
              AND json_type(u.value,'$.character_id')='text'
              AND length(u.value ->> '$.character_id') BETWEEN 1 AND 128
            GROUP BY champion_id ORDER BY support DESC,champion_id LIMIT ?''',
            (cohort['set_number'], cohort['patch'], cohort['queue'], since_ms, now_ms, MAX_CHAMPIONS)).fetchall()
        allowed = {r['champion_id'] for r in ids}
        champions: dict[str, dict[str, Any]] = {}
        cursor = db.execute('''SELECT b.match_id,b.units,b.placement
            FROM boards b JOIN matches m ON m.match_id=b.match_id
            WHERE b.set_number IS ? AND b.patch IS ? AND b.queue=?
              AND m.played_at_ms BETWEEN ? AND ?''',
            (cohort['set_number'], cohort['patch'], cohort['queue'], since_ms, now_ms))
        for board in cursor:
            units = normalized_build(board['units'])
            if units is None or board['placement'] not in range(1, 9):
                continue
            by_champion: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for unit in units:
                if unit['unit_id'] in allowed:
                    by_champion[unit['unit_id']].append(unit)
            for uid, copies in by_champion.items():
                champion = champions.setdefault(uid, {'stats': _pool(), 'stars': Counter(), 'combos': {}})
                _observe(champion['stats'], board['match_id'], board['placement'])
                # Board-level star presence; identical copies count once per star.
                champion['stars'].update({str(u['stars']) for u in copies if u['stars'] is not None})
                trios = {tuple(u['items']) for u in copies if u['items'] is not None and len(u['items']) == 3}
                for trio in trios:
                    pool = champion['combos'].setdefault(trio, _pool())
                    _observe(pool, board['match_id'], board['placement'])
    rows = []
    for uid, champion in sorted(champions.items()):
        combos = []
        for items, pool in champion['combos'].items():
            if pool['sample'] < 20 or len(pool['matches']) < 10:
                continue
            combos.append({'items': list(items), **_metrics(pool), 'patch': patch,
                           'source_kind': 'match_observation'})
        # Same shrinkage prior as local meta; raw metrics remain unchanged.
        def rank(combo: dict[str, Any]) -> tuple[Any, ...]:
            q = combo['matches'] / (combo['matches'] + 20)
            return (q * combo['avg_placement'] + (1 - q) * 4.5, -combo['matches'], combo['items'])
        combos.sort(key=rank)
        stats = {**_metrics(champion['stats']), 'star_distribution': dict(sorted(champion['stars'].items())) or None}
        rows.append({'champion_id': uid, 'name': None, 'cost': None, 'traits': None,
                     'set_number': cohort['set_number'], 'patch': patch, 'queue': cohort['queue'],
                     'stats': stats,
                     'items_top3': combos[:3], 'source': None,
                     'provenance': {'source_kind': 'match_observation', 'since_ms': since_ms,
                                    'until_ms': now_ms, 'patch_raw': cohort['patch'],
                                    'ranking_method': 'adjusted_avg_placement; prior=4.5, matches/(matches+20)',
                                    'minimum_boards': 20, 'minimum_matches': 10}})
    return rows
