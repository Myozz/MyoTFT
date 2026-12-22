"""Bounded public TFTactics snapshot importer; never executes publisher JavaScript."""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any
import unicodedata
from urllib.request import Request, urlopen

SOURCE = 'https://tftactics.gg/tierlist/team-comps/'
ACADEMY = 'https://tftacademy.com/api/tierlist/comps?set=19'


def key(name: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKD', name).lower() if c.isalnum())


def decode_payloads(script: str) -> list[Any]:
    strings = re.findall(r"JSON.parse\('((?:\\.|[^'\\])*)'\)", script)
    if not strings:
        raise ValueError('publisher payload format changed')
    return [json.loads(ast.literal_eval("'" + value + "'")) for value in strings]


def normalize_source(payloads: list[Any], catalog: dict[str, Any], fetched: str, bundle: str) -> dict[str, Any]:
    metadata = next((p for p in payloads if isinstance(p, dict) and 'Set' in p), {})
    if str(metadata.get('Set')) != '19' or not re.fullmatch(r'19\.\d+', str(metadata.get('Ver'))):
        raise ValueError('source is not a verified Set19 snapshot')
    records = [r for p in payloads if isinstance(p, list) for r in p if isinstance(r, dict) and 19 in r.get('set', [])]
    aliases: dict[str, dict[str, list[str]]] = {}
    for group in ['champions', 'traits', 'items', 'augments']:
        aliases[group] = {}
        for identity, asset in catalog[group].items():
            aliases[group].setdefault(key(asset['name']), []).append(identity)
    # Reviewed against Blitz Set19 apiKey/origin records; no generic ID rewriting.
    for name, identity in {'Nunu': 'DA_Nunu19', 'Akali True Damage': 'DA_Akali_TrueDamage19',
                           'Akali KDA': 'DA_AkaliKDA19'}.items():
        if identity in catalog['champions']:
            aliases['champions'][key(name)] = [identity]
    def resolve(group: str, name: str) -> str | None:
        ids = aliases[group].get(key(name), [])
        return ids[0] if len(ids) == 1 else None
    # Seraphine has three forms; only map a source entry with an explicit unique name.
    champion_traits: dict[str, list[str]] = {}
    traits: dict[str, Any] = {}
    for row in records:
        if 'origin' in row and 'type' in row:
            identity = resolve('champions', row['name'])
            if identity:
                champion_traits[identity] = sorted({t for name in row['origin'] + row['type'] if (t := resolve('traits', name))})
        if isinstance(row.get('bonus'), list):
            identity = resolve('traits', row['name'])
            thresholds = sorted({b['count'] for b in row['bonus'] if isinstance(b, dict) and type(b.get('count')) is int and 0 < b['count'] <= 20})
            if identity and thresholds:
                traits[identity] = {'thresholds': thresholds}
    guides = []
    for row in records:
        if not isinstance(row.get('characters'), list):
            continue
        late = []
        valid = True
        for unit in row['characters']:
            identity = resolve('champions', unit['name'])
            position = re.fullmatch(r'p([1-9]|1\d|2[0-8])', str(unit.get('position')))
            if not identity or not position:
                valid = False
                break
            late.append({'unit_id': identity, 'cell': int(position[1]) - 1,
                         'stars': unit.get('level'),
                         'items': [i for name in unit.get('items', []) if (i := resolve('items', name))]})
        if not valid or not late or len({u['cell'] for u in late}) != len(late):
            continue
        guides.append({'name': row['name'], 'editorialTier': {1: 'S', 2: 'A', 3: 'B', 4: 'C', 5: 'D'}.get(row.get('tier')),
                       'playstyle': row.get('playstyle', ''),
                       'late': late, 'mid': [i for n in row.get('mid', []) if (i := resolve('champions', n))],
                       'optional': sorted({i for swap in row.get('replacements', []) for n in swap.get('in', []) if (i := resolve('champions', n))})})
    return {'source': SOURCE, 'bundle': bundle, 'fetchedAt': fetched, 'set': 19, 'patch': metadata['Ver'],
            'championTraits': champion_traits, 'traits': traits, 'guides': guides}


def download(url: str) -> bytes:
    with urlopen(Request(url, headers={'User-Agent': 'MyoTFT-static-catalog/1.0'}), timeout=30) as response:
        content = response.read(12 * 1024 * 1024 + 1)
    if len(content) > 12 * 1024 * 1024:
        raise ValueError('source exceeds size limit')
    return content


def enrich_academy(snapshot: dict[str, Any], payload: dict[str, Any]) -> None:
    """Join only exact champion multisets, with separate source attribution."""
    from collections import Counter
    original = list(snapshot['guides'])
    guides = []
    for row in payload['guides']:
        if row.get('set') != 19 or not row.get('isPublic') or not row.get('finalComp'):
            continue
        final = row['finalComp']
        peer = next((g for g in original if Counter(u['unit_id'] for u in g['late']) == Counter(u['apiName'] for u in final)), None)
        def units(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [{'unit_id': u['apiName'], 'cell': None, 'items': u.get('items', []),
                     'stars': u.get('stars') if u.get('stars') in (1, 2, 3, 4) else None} for u in entries]
        late = units(final)
        if peer:
            positions = {u['unit_id']: u['cell'] for u in peer['late']}
            for unit in late:
                unit['cell'] = positions[unit['unit_id']]
        guides.append({'name': row.get('metaTitle') or row['title'], 'playstyle': row.get('style', ''),
                       'source': 'https://tftacademy.com/tierlist/comps/' + row['compSlug'],
                       'updated': row.get('updated'), 'late': late,
                       'positionSource': SOURCE if peer else None,
                       'early': units(row.get('earlyComp', [])), 'mid': peer['mid'] if peer else [],
                       'midSource': SOURCE if peer else None,
                       'optional': sorted({u['apiName'] for u in row.get('maxCap', []) + row.get('levelUpUnits', []) if u['apiName'].startswith('DA_')}),
                       'augments': sorted({u['apiName'] for u in row.get('augments', []) + row.get('overlayAugments', []) if not u.get('disabled')})})
    if not guides:
        raise ValueError('academy has no public Set19 guides')
    snapshot['academySource'] = ACADEMY
    snapshot['guides'] = guides


def academy_ratings(payload: dict[str, Any]) -> list[dict[str, Any]]:
    from service.meta_catalog import TIER_SCORES
    return [{'name': r.get('metaTitle') or r['title'],
             'url': 'https://tftacademy.com/tierlist/comps/' + r['compSlug'],
             'tier': r['tier'], 'units': [u['apiName'] for u in r['finalComp']]}
            for r in payload['guides'] if r.get('set') == 19 and r.get('isPublic')
            and r.get('finalComp') and r.get('tier') in TIER_SCORES]


def add_guide_ratings(snapshot: dict[str, Any],
                      providers: list[tuple[str, list[dict[str, Any]], str | None]]) -> None:
    from service.meta_catalog import canonical_units, TIER_SCORES
    for guide in snapshot['guides']:
        identity = canonical_units([u['unit_id'] for u in guide['late']])
        ratings = []
        for provider, rows, patch in providers:
            for row in rows:
                if canonical_units(row['units']) == identity:
                    ratings.append({'source':provider, 'url':row['url'], 'tier':row['tier'],
                                    'score':TIER_SCORES[row['tier']], 'patch':patch})
                    break
        if ratings:
            guide['ratings'] = ratings


def sync(root: Path, database: Path | None = None) -> None:
    from service.meta_catalog import MetaCatalog
    import os
    database = database or Path(os.environ.get('MYOTFT_META_DATABASE',
        'D:/Temp/MyoTFT/reference_meta.sqlite3' if os.name == 'nt' else str(root / 'reference_meta.sqlite3')))
    html = download(SOURCE).decode('utf-8')
    path = re.search(r'src="(/static/js/main\.[a-f0-9]+\.chunk\.js)"', html)
    if not path:
        raise ValueError('publisher bundle not found')
    bundle = 'https://tftactics.gg' + path[1]
    raw = download(bundle)
    # Use English catalog only as a name-to-official-ID bridge.
    catalog = json.loads((root / 'src/data/tft-assets.json').read_text(encoding='utf-8'))
    for group, filename in [('champions', 'champion'), ('traits', 'trait'), ('items', 'item'), ('augments', 'augments')]:
        data = json.loads(download(f"https://ddragon.leagueoflegends.com/cdn/{catalog['version']}/data/en_US/tft-{filename}.json"))
        catalog[group] = {r['id']: r for r in data['data'].values()}
    payloads = decode_payloads(raw.decode('utf-8'))
    output = normalize_source(payloads, catalog, datetime.now(timezone.utc).isoformat(), bundle)
    if not output['guides'] or not output['championTraits'] or not output['traits']:
        raise ValueError('empty normalized source; previous snapshot preserved')
    output['bundleSha256'] = hashlib.sha256(raw).hexdigest()
    tactics_rows = [{'name':g['name'], 'url':SOURCE, 'tier':g['editorialTier'],
                     'units':[u['unit_id'] for u in g['late']]}
                    for g in output['guides'] if g.get('editorialTier')]
    catalog_db = MetaCatalog(database)
    # Retain only public, bounded decoded inputs, not unrelated bundled application data.
    catalog_db.ingest('TFTactics', bundle, {'metadata': {'set':19,'patch':output['patch']},
                       'records':[r for p in payloads if isinstance(p,list) for r in p
                                  if isinstance(r,dict) and 19 in r.get('set',[]) and isinstance(r.get('characters'),list)],
                       'response_sha256':output['bundleSha256']}, tactics_rows,
                      set_number=19, patch=output['patch'])
    academy_raw = download(ACADEMY)
    academy_payload = json.loads(academy_raw)
    academy_rows = academy_ratings(academy_payload)
    public_payload = {'guides':[r for r in academy_payload['guides'] if r.get('isPublic') and r.get('set') == 19]}
    catalog_db.ingest('TFTAcademy', ACADEMY, public_payload, academy_rows, set_number=19)
    enrich_academy(output, academy_payload)
    from service.meta_schema import meta_record
    output['records'] = [meta_record(
        record_id=guide.get('compSlug', str(index)), kind='editorial_guide', provider='TFTAcademy',
        url=guide.get('source'), set_number=19, patch=None,
        units=guide.get('late'), augments=guide.get('augments'),
        stages={'early': guide.get('early'), 'mid': guide.get('mid'), 'late': guide.get('late')},
        items={'carousel': guide.get('carousel')}, editorial={'tier': None},
        provenance={'evidence_kind': 'publisher_editorial'}, fetched_at=output.get('fetchedAt'))
        for index, guide in enumerate(output['guides'])]
    add_guide_ratings(output, [('TFTAcademy',academy_rows,None), ('TFTactics',tactics_rows,output['patch'])])
    output['academySha256'] = hashlib.sha256(academy_raw).hexdigest()
    destination = root / 'src/data/meta-guides.json'
    archive_dir = root / 'src/data/archive'
    if destination.exists():
        previous = destination.read_bytes()
        previous_sha = hashlib.sha256(previous).hexdigest()
        current_sha = hashlib.sha256(json.dumps(output, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()
        if previous_sha != current_sha:
            archive_dir.mkdir(parents=True, exist_ok=True)
            try:
                previous_patch = json.loads(previous).get('patch') or 'unknown'
            except (TypeError, ValueError):
                previous_patch = 'unknown'
            archive_name = f"meta-guides-set{output['set']}-patch{previous_patch}-{previous_sha[:16]}.json"
            archive_path = archive_dir / archive_name
            if not archive_path.exists():
                archive_path.write_bytes(previous)
    temporary = destination.with_suffix('.tmp')
    temporary.write_text(json.dumps(output, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    temporary.replace(destination)
    print(json.dumps({k: len(output[k]) for k in ['guides', 'championTraits', 'traits']}))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Refresh public guides and durable editorial history')
    parser.add_argument('--database', type=Path, help='SQLite catalog path (or MYOTFT_META_DATABASE)')
    arguments = parser.parse_args()
    sync(Path(__file__).resolve().parents[1], database=arguments.database)
