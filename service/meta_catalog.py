"""Durable editorial history; grades are not statistical placement/win rates."""
from __future__ import annotations

from contextlib import contextmanager, closing
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Iterator

TIER_SCORES = {'S': 90.0, 'A': 75.0, 'B': 60.0, 'C': 45.0, 'D': 25.0}
MAX_RAW_BYTES = 12 * 1024 * 1024
MAX_AGE_MS = 7 * 86400000


def canonical_units(units: list[str]) -> str:
    if not isinstance(units, list) or not units or any(not isinstance(u, str) or not u for u in units):
        raise ValueError('nonempty canonical unit multiset required')
    return json.dumps(sorted(units), separators=(',', ':'))


def known_patch(patch: str | None) -> str | None:
    return patch if isinstance(patch, str) and re.fullmatch(r'\d+\.\d+', patch) else None


class MetaCatalog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS source_snapshots(
                    id INTEGER PRIMARY KEY, provider TEXT NOT NULL, url TEXT NOT NULL,
                    schema_version TEXT NOT NULL, set_number INTEGER NOT NULL, patch TEXT,
                    sha256 TEXT NOT NULL, raw_json TEXT NOT NULL,
                    fetched_at_ms INTEGER NOT NULL, last_seen_ms INTEGER NOT NULL,
                    UNIQUE(provider,schema_version,set_number,patch,sha256));
                CREATE TABLE IF NOT EXISTS editorial_ratings(
                    id INTEGER PRIMARY KEY, snapshot_id INTEGER NOT NULL REFERENCES source_snapshots(id),
                    name TEXT NOT NULL, url TEXT NOT NULL, unit_multiset TEXT NOT NULL,
                    tier TEXT NOT NULL, score REAL NOT NULL,
                    UNIQUE(snapshot_id,url,unit_multiset));
                CREATE TABLE IF NOT EXISTS rating_units(
                    rating_id INTEGER NOT NULL REFERENCES editorial_ratings(id),
                    unit_id TEXT NOT NULL, copies INTEGER NOT NULL,
                    PRIMARY KEY(rating_id,unit_id));
                CREATE INDEX IF NOT EXISTS ratings_board ON editorial_ratings(unit_multiset);
                CREATE INDEX IF NOT EXISTS snapshots_provider ON source_snapshots(provider,set_number,last_seen_ms);
            ''')

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            with db:
                yield db

    def ingest(self, provider: str, url: str, raw: Any, ratings: list[dict[str, Any]], *,
               set_number: int, patch: str | None = None, fetched_at_ms: int | None = None,
               schema_version: str = '1') -> int:
        now = int(time.time()*1000) if fetched_at_ms is None else fetched_at_ms
        if patch is not None and known_patch(patch) is None:
            raise ValueError('invalid patch')
        body = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
        if len(body.encode('utf-8')) > MAX_RAW_BYTES:
            raise ValueError('source exceeds size limit')
        digest = hashlib.sha256(body.encode('utf-8')).hexdigest()
        if not ratings:
            raise ValueError('empty ratings; last good preserved')
        normalized = []
        seen = set()
        for row in ratings:
            if row['tier'] not in TIER_SCORES:
                raise ValueError('unsupported editorial tier')
            units = canonical_units(row['units'])
            identity = (row['url'], units)
            if identity not in seen:
                normalized.append((row, units))
                seen.add(identity)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('''SELECT id FROM source_snapshots WHERE provider=? AND url=?
                AND schema_version=? AND set_number=? AND patch IS ? AND sha256=?''',
                (provider, url, schema_version, set_number, patch, digest)).fetchone()
            if old:
                db.execute('UPDATE source_snapshots SET last_seen_ms=MAX(last_seen_ms,?) WHERE id=?', (now, old['id']))
                return old['id']
            cursor = db.execute('INSERT INTO source_snapshots VALUES (NULL,?,?,?,?,?,?,?,?,?)',
                                (provider,url,schema_version,set_number,patch,digest,body,now,now))
            snapshot_id = cursor.lastrowid
            for row, units in normalized:
                rating = db.execute('INSERT INTO editorial_ratings VALUES(NULL,?,?,?,?,?,?)',
                                    (snapshot_id,row['name'],row['url'],units,row['tier'],TIER_SCORES[row['tier']]))
                db.executemany('INSERT INTO rating_units VALUES(?,?,?)',
                               [(rating.lastrowid,u,n) for u,n in Counter(json.loads(units)).items()])
            return snapshot_id

    def lookup(self, units: list[str], set_number: int, patch: str | None, *,
               now_ms: int) -> list[dict[str, Any]]:
        with self.connect() as db:
            return lookup(db, units, set_number, patch, now_ms)


def lookup(db: sqlite3.Connection, units: list[str], set_number: int | None,
           patch: str | None, now_ms: int) -> list[dict[str, Any]]:
    # Only latest successful provider snapshot: never resurrect a removed guide or an old patch.
    candidates = db.execute('''SELECT s.provider name,r.url,r.tier,r.score,s.patch
        FROM source_snapshots s JOIN editorial_ratings r ON r.snapshot_id=s.id
        WHERE s.set_number=? AND r.unit_multiset=? AND s.last_seen_ms BETWEEN ? AND ?
        AND NOT EXISTS (SELECT 1 FROM source_snapshots newer
            WHERE newer.provider=s.provider AND newer.set_number=s.set_number
            AND (newer.last_seen_ms>s.last_seen_ms OR (newer.last_seen_ms=s.last_seen_ms AND newer.id>s.id)))
        ORDER BY s.provider,r.url''',
        (set_number,canonical_units(units),now_ms-MAX_AGE_MS,now_ms)).fetchall()
    local_patch = known_patch(patch)
    # Unknown-local cannot establish which known source patch is relevant. Unknown-source stays provisional.
    sources = {}
    for candidate in candidates:
        row = dict(candidate)
        if row['patch'] is not None and row['patch'] != local_patch:
            continue
        # One vote per provider even if multiple guide URLs share the exact board.
        sources.setdefault(row['name'], row)
    return list(sources.values())


def attach_rankings(path: Path, rows: list[dict[str, Any]], *, now_ms: int) -> None:
    path = Path(path)
    if not path.is_file():
        return
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            pending = []
            for row in rows:
                sources = lookup(db, json.loads(row['comp']), row['set_number'], row['patch'], now_ms)
                if not sources:
                    continue
                weight = row['matches'] / (row['matches'] + 20)
                external = sum(s['score'] for s in sources) / len(sources)
                combined = weight * row['power_score'] + (1-weight) * external
                provisional = row['sample'] < 20 or row['matches'] < 10 or known_patch(row['patch']) is None or any(s['patch'] is None for s in sources)
                pending.append((row, {'local_score':row['power_score'], 'external_score':external,
                    'local_weight':weight, 'source_count':len(sources), 'combined_score':combined,
                    'combined_tier':next(t for t,n in [('S',80),('A',65),('B',50),('C',35),('D',0)] if combined>=n),
                    'sources':sources, 'provisional':provisional}))
            for row, ranking in pending:
                row['ranking'] = ranking
    except (sqlite3.Error, ValueError, TypeError, KeyError):
        # Optional reference data must never break observed statistics.
        return
