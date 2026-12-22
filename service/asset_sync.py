"""Download a pinned official TFT Data Dragon catalog and verify every PNG."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
from typing import Any
from urllib.parse import quote

CDN = 'https://ddragon.leagueoflegends.com/cdn'
GROUPS = {'tft-champion', 'tft-item', 'tft-trait', 'tft-augment'}


def asset_record(raw: dict[str, Any], version: str) -> dict[str, Any]:
    image = raw['image']
    group = image['group']
    if group not in GROUPS or re.fullmatch(r'\d+\.\d+\.\d+', version) is None:
        raise ValueError('invalid asset group/version')
    def path(filename: str) -> str:
        if re.fullmatch(r'[A-Za-z0-9_+.-]+\.png', filename) is None or '..' in filename:
            raise ValueError('invalid image filename')
        return f'/tft/{version}/{group}/{filename}'
    record = {'id': raw['id'], 'name': raw['name'], 'icon': path(image.get('icon', image['full']))}
    if image.get('icon'):
        record['splash'] = path(image['full'])
    for key in ['cost', 'description']:
        if key in raw:
            record[key] = raw[key]
    return record


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + '.part')
    subprocess.run(['curl', '--fail', '--silent', '--show-error', '--location',
                    '--retry', '2', '--max-time', '45', '--max-filesize', '8388608',
                    url, '--output', str(temporary)], check=True)
    temporary.replace(target)


def sync(version: str, locale: str, root: Path) -> None:
    if re.fullmatch(r'\d+\.\d+\.\d+', version) is None or locale not in {'vi_VN', 'en_US'}:
        raise ValueError('invalid version or locale')
    output = root / 'public' / 'tft'
    catalog: dict[str, Any] = {'version': version, 'locale': locale,
        'source': 'https://developer.riotgames.com/docs/tft#data-dragon',
        'downloadedAt': datetime.now(timezone.utc).isoformat()}
    images: set[str] = set()
    for category, filename in [('champions', 'champion'), ('traits', 'trait'), ('items', 'item'), ('augments', 'augments')]:
        target = output / version / f'tft-{filename}.{locale}.json'
        download(f'{CDN}/{version}/data/{locale}/tft-{filename}.json', target)
        raw = json.loads(target.read_text(encoding='utf-8'))
        records = {record['id']: asset_record(record, version) for record in raw['data'].values()}
        catalog[category] = records
        for record in records.values():
            images.add(record['icon'])
            if 'splash' in record:
                images.add(record['splash'])
    unlock_file = output / version / f'tft-unlockable.{locale}.json'
    download(f'{CDN}/{version}/data/{locale}/tft-unlockable.json', unlock_file)
    unlock_data = json.loads(unlock_file.read_text(encoding='utf-8'))
    if unlock_data.get('type') != 'tft-unlockable' or unlock_data.get('version') != version:
        raise ValueError('unlock metadata version mismatch')
    catalog['unlocks'] = unlock_data['data']
    def image(relative: str) -> tuple[str, str, int]:
        target = root / 'public' / relative.lstrip('/')
        if not target.exists():
            suffix = relative.split(f'/tft/{version}/', 1)[1]
            download(f'{CDN}/{version}/img/{quote(suffix)}', target)
        content = target.read_bytes()
        if not content.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('asset is not PNG: ' + relative)
        return relative, hashlib.sha256(content).hexdigest(), len(content)
    with ThreadPoolExecutor(max_workers=8) as executor:
        receipts = list(executor.map(image, sorted(images)))
    catalog['imageCount'] = len(receipts)
    catalog['totalBytes'] = sum(size for _, _, size in receipts)
    serialized = json.dumps(catalog, ensure_ascii=False, separators=(',', ':'))
    (output / 'catalog.json').write_text(serialized, encoding='utf-8')
    bundled = root / 'src' / 'data'
    bundled.mkdir(exist_ok=True)
    (bundled / 'tft-assets.json').write_text(serialized, encoding='utf-8')
    (output / version / 'checksums.json').write_text(json.dumps(receipts), encoding='utf-8')
    print(json.dumps({'version': version, 'images': len(receipts), 'bytes': catalog['totalBytes'],
                      'records': {key: len(catalog[key]) for key in ['champions', 'traits', 'items', 'augments']}}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--version', required=True)
    parser.add_argument('--locale', default='vi_VN')
    args = parser.parse_args()
    sync(args.version, args.locale, Path(__file__).resolve().parents[1])
