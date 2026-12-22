"""Versioned exact-composition tiers from recent observed ranked boards."""
from __future__ import annotations

import re
import math
from collections import defaultdict
from collections import Counter
import json
import os
from pathlib import Path
import time
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from service.pipeline import CompositionStore

METHOD = {'version': 'exact-board-v2', 'grouping': 'exact unit multiset; separated by set/patch/queue',
          'window_days': 7, 'minimum_boards': 20, 'minimum_matches': 10,
          'prior_boards': 20, 'prior_placement': 4.5,
          'formula': '100*(0.40*avg_quality+0.30*adjusted_top4+0.15*win_quality+0.10*consistency+0.05*popularity)',
          'weights': {'avg_quality': .40, 'top4': .30, 'win': .15, 'consistency': .10, 'pick_rate': .05},
          'thresholds': {'S': 80, 'A': 65, 'B': 50, 'C': 35, 'D': 0},
          'shrinkage': 'Q=distinct_matches/(distinct_matches+20); prior avg=4.5, top4=.5, win=.125, bottom2=.25',
          'normalization': 'avg_quality=(8-adjusted_avg)/7; win_quality=min(1,adjusted_win/.35); consistency=1-adjusted_bottom2; popularity=min(1,sqrt(pick_rate/.02))',
          'pick_rate_basis': 'observed final boards in same set/patch/queue over 7 days; not intention to play',
          'unknown_patch': 'provisional; may include multiple patches'}

FAMILY_METHOD = {
    'version': 'comp-family-v1',
    'items_ignored': True,
    'strict_core_ratio': 0.80,
    'relaxed_core_ratio': 0.70,
    'relaxed_trait_ratio': 0.80,
    'minimum_relaxed_shared_units': 4,
    'boundary': 'same set, patch and queue only',
}


def _trait_counts(units: list[str], trait_map: dict[str, list[str]]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for unit in set(units):
        counts.update(set(trait_map.get(unit, [])))
    return counts


def family_similarity(left: list[str], right: list[str], trait_map: dict[str, list[str]] | None = None) -> bool:
    """Return whether two item-agnostic boards are one comp family.

    A strict 80% overlap of the smaller board handles ordinary one-unit swaps.
    A relaxed 70% core overlap is accepted only when at least four units are
    shared and 80% of the trait-count mass is retained. Items never participate.
    """
    left_set, right_set = set(left), set(right)
    if not left_set or not right_set:
        return False
    shared = len(left_set & right_set)
    core_ratio = shared / min(len(left_set), len(right_set))
    if core_ratio >= FAMILY_METHOD['strict_core_ratio']:
        return True
    if trait_map is None or shared < FAMILY_METHOD['minimum_relaxed_shared_units']:
        return False
    left_traits, right_traits = _trait_counts(left, trait_map), _trait_counts(right, trait_map)
    trait_mass = max(sum(left_traits.values()), sum(right_traits.values()), 1)
    trait_overlap = sum((left_traits & right_traits).values()) / trait_mass
    return core_ratio >= FAMILY_METHOD['relaxed_core_ratio'] and trait_overlap >= FAMILY_METHOD['relaxed_trait_ratio']


def _variant_summary(canonical: dict[str, Any], variant: dict[str, Any]) -> dict[str, Any]:
    base = json.loads(canonical['comp'])
    alternative = json.loads(variant['comp'])
    removed = sorted(set(base) - set(alternative))
    added = sorted(set(alternative) - set(base))
    replacements = [{'from_unit_id': old, 'to_unit_id': new} for old, new in zip(removed, added)]
    return {'units': alternative, 'replacements': replacements, 'sample': variant['sample'],
            'matches': variant['matches'], 'tier': variant['tier'], 'power_score': variant['power_score']}


def collapse_comp_families(rows: list[dict[str, Any]], trait_map: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """Collapse close exact-board rows into the best representative plus variants."""
    families: list[dict[str, Any]] = []
    ordered = sorted(rows, key=lambda row: (-row.get('power_score', 0), -row.get('sample', 0), row['comp']))
    for row in ordered:
        units = json.loads(row['comp'])
        family = next((candidate for candidate in families
                       if candidate['canonical']['patch'] == row['patch']
                       and candidate['canonical']['queue'] == row['queue']
                       and candidate['canonical']['set_number'] == row['set_number']
                       and family_similarity(json.loads(candidate['canonical']['comp']), units, trait_map)), None)
        if family is None:
            canonical = dict(row)
            canonical['variants'] = []
            families.append({'canonical': canonical})
        else:
            family['canonical']['variants'].append(_variant_summary(family['canonical'], row))
    for family in families:
        family['canonical']['variants'] = sorted(family['canonical']['variants'],
            key=lambda variant: (-variant['power_score'], -variant['sample'], json.dumps(variant['units'])))[:8]
    return [family['canonical'] for family in families]


def _load_trait_map() -> dict[str, list[str]]:
    catalog_path = Path(os.environ.get('MYOTFT_META_GUIDES_PATH', Path(__file__).resolve().parents[1] / 'src/data/meta-guides.json'))
    try:
        payload = json.loads(catalog_path.read_text(encoding='utf-8'))
        if isinstance(payload.get('championTraits'), dict):
            return {str(unit): [str(trait) for trait in traits if isinstance(trait, str)]
                    for unit, traits in payload['championTraits'].items() if isinstance(traits, list)}
    except (OSError, ValueError, TypeError):
        pass
    return {}


def decorate_meta_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Apply bounded family grouping to an existing aggregate snapshot."""
    meta = snapshot.get('meta')
    if not isinstance(meta, dict) or not isinstance(meta.get('rows'), list):
        return snapshot
    if isinstance(meta.get('method'), dict) and meta['method'].get('family_grouping', {}).get('version') == FAMILY_METHOD['version']:
        return snapshot
    result = dict(snapshot)
    result_meta = dict(meta)
    result_meta['rows'] = collapse_comp_families(meta['rows'], _load_trait_map())
    result_meta['method'] = {**dict(meta.get('method', {})), 'family_grouping': FAMILY_METHOD}
    result['meta'] = result_meta
    return result


def build_meta(store: CompositionStore, *, now_ms: int | None = None) -> dict[str, Any]:
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    since = now_ms - 7 * 86400000
    with store._connection() as db:
        # Use actual played time, never ingestion time, and rank only standard TFT.
        groups = db.execute('''SELECT b.patch,b.queue,b.set_number,b.comp,COUNT(*) sample,
            COUNT(DISTINCT b.match_id) matches, AVG(b.placement) average_placement,
            AVG(b.placement<=4) top4_rate,AVG(b.placement=1) win_rate,
            AVG(b.placement>=7) bottom2_rate,AVG(b.placement*b.placement) mean_squared,
            SUM(b.placement=1) p1,SUM(b.placement=2) p2,SUM(b.placement=3) p3,SUM(b.placement=4) p4,
            SUM(b.placement=5) p5,SUM(b.placement=6) p6,SUM(b.placement=7) p7,SUM(b.placement=8) p8
            FROM boards b JOIN matches m ON m.match_id=b.match_id
            WHERE b.queue=1100 AND m.played_at_ms>=? AND m.played_at_ms<=?
            GROUP BY b.patch,b.queue,b.set_number,b.comp''', (since, now_ms)).fetchall()
    rows: list[dict[str, Any]] = []
    totals: dict[tuple[Any, ...], int] = defaultdict(int)
    for group in groups:
        totals[(group['set_number'], group['patch'], group['queue'])] += group['sample']
    for group in groups:
        row = dict(group)
        q = row['matches'] / (row['matches'] + 20)
        adjusted = q * row['average_placement'] + (1 - q) * 4.5
        top4 = q * row['top4_rate'] + (1-q) * .5
        win = q * row['win_rate'] + (1-q) * .125
        bottom = q * row['bottom2_rate'] + (1-q) * .25
        pick = row['sample'] / totals[(row['set_number'], row['patch'], row['queue'])]
        components = {'avg_quality': (8-adjusted)/7, 'top4': top4, 'win': min(1, win/.35),
                      'consistency': 1-bottom, 'pick_rate': min(1, math.sqrt(pick/.02))}
        score = 100 * sum(METHOD['weights'][key] * value for key, value in components.items())
        eligible = row['sample'] >= 20 and row['matches'] >= 10
        row['adjusted_placement'] = adjusted
        row['power_score'] = score
        row['score_breakdown'] = {key: value * METHOD['weights'][key] * 100 for key, value in components.items()}
        row['confidence_weight'] = q
        row['pick_rate'] = pick
        row['placement_stddev'] = math.sqrt(max(0, row.pop('mean_squared') - row['average_placement'] ** 2))
        row['stability'] = 'highroll' if win >= .18 and bottom >= .20 and row['placement_stddev'] >= 2.2 else ('consistent' if top4 >= .60 and bottom <= .18 else 'balanced')
        row['placement_histogram'] = [row.pop(f'p{place}') for place in range(1, 9)]
        row['tier'] = next((tier for tier, minimum in METHOD['thresholds'].items() if score >= minimum), 'D') if eligible else 'U'
        row['provisional'] = re.fullmatch(r'\d+\.\d+', row['patch']) is None
        rows.append(row)
    # Include ranked candidates before the long tail; do not rank only a popularity top-500 subset.
    rows.sort(key=lambda row: (row['tier'] == 'U', -row['power_score'], -row['sample'], row['comp']))
    total_groups = len(rows)
    eligible_groups = sum(row['tier'] != 'U' for row in rows)
    from service.builds import attach_builds
    selected = rows[:500]
    attach_builds(store, selected, since, now_ms)
    from pathlib import Path
    from service.meta_catalog import attach_rankings
    attach_rankings(Path(store.database_path).with_name('reference_meta.sqlite3'), selected, now_ms=now_ms)
    trait_map = _load_trait_map()
    # Family clustering is deliberately bounded to the displayed candidate set;
    # running pairwise comparisons over every long-tail exact board would make
    # the aggregate worker exceed its refresh budget on the large VPS database.
    selected = collapse_comp_families(selected, trait_map)
    selected.sort(key=lambda row: (row['tier'] == 'U', -row['power_score'], -row['sample'], row['comp']))
    from service.champion_meta import build_champion_stats
    champion_stats = build_champion_stats(store, since_ms=since, now_ms=now_ms)
    return {'method': {**METHOD, 'family_grouping': FAMILY_METHOD}, 'generated_at_ms': now_ms, 'since_ms': since,
            'total_groups': total_groups, 'eligible_groups': eligible_groups,
            'rows': selected, 'champion_stats': champion_stats}
