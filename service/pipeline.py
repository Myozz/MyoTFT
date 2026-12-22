"""Opt-in sequential collector. Route evidence must be reviewed before live use."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from service.private_service import StatsStore, validate_match
from service.riot_experimental import _transport, RiotError
from service.rate_budget import RateBudget

LOG = logging.getLogger('myotft.collector')


class UpstreamStatusError(RiotError):
    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f'upstream HTTP {status}')


class CompositionStore(StatsStore):
    def enqueue_matches(self, match_ids: Any) -> None:
        """Validate discovery before atomically enqueueing unseen VN matches."""
        if not isinstance(match_ids, list) or any(not isinstance(value, str) for value in match_ids):
            raise ValueError('invalid match history DTO')
        with self._connection() as db:
            for match_id in match_ids:
                if re.fullmatch(r'VN2_[0-9]+', match_id):
                    db.execute('''INSERT OR IGNORE INTO pipeline_pending
                        SELECT ? WHERE NOT EXISTS (SELECT 1 FROM detail_matches WHERE id=?)
                        AND NOT EXISTS (SELECT 1 FROM pipeline_quarantine WHERE id=?)''',
                        (match_id, match_id, match_id))

    def __init__(self, path: Path) -> None:
        super().__init__(path)
        with self._connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS detail_matches(id TEXT PRIMARY KEY, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS boards(match_id TEXT, slot INTEGER, patch TEXT,
                    queue INTEGER, comp TEXT, placement INTEGER, units TEXT, augments TEXT,
                    PRIMARY KEY(match_id,slot));
                CREATE TABLE IF NOT EXISTS pipeline_state(key TEXT PRIMARY KEY,value TEXT);
                CREATE TABLE IF NOT EXISTS pipeline_pending(id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS pipeline_quarantine(
                    id TEXT PRIMARY KEY, reason TEXT NOT NULL, observed REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS pipeline_seeds(
                    puuid TEXT PRIMARY KEY,division TEXT,observed REAL,next_scan REAL DEFAULT 0);
            ''')
            columns = {row[1] for row in db.execute('PRAGMA table_info(boards)')}
            if 'set_number' not in columns:
                db.execute('ALTER TABLE boards ADD COLUMN set_number INTEGER')
            db.execute('CREATE INDEX IF NOT EXISTS boards_comp_lookup ON boards(comp,queue,set_number,patch)')

    def ingest_match(self, payload: Any) -> bool:
        match_id, _, version, queue, _ = validate_match(payload)
        patch_match = re.search(r'(\d+\.\d+)', version)
        patch = patch_match.group(1) if patch_match else version
        rows = []
        for slot, participant in enumerate(payload['info']['participants']):
            units = participant.get('units')
            if not isinstance(units, list) or not units:
                raise ValueError('unit DTO missing')
            if any(not isinstance(unit, dict) for unit in units):
                raise ValueError('invalid unit DTO')
            names = [unit.get('character_id') for unit in units]
            if not all(isinstance(name, str) and name for name in names):
                raise ValueError('invalid character identifier')
            names.sort()
            rows.append((match_id, slot, patch, queue, json.dumps(names),
                         participant['placement'], json.dumps(units),
                         json.dumps(participant.get('augments')), payload['info'].get('tft_set_number')))
        with self._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            inserted = db.execute('INSERT OR IGNORE INTO detail_matches VALUES (?,?)',
                                  (match_id, json.dumps(payload))).rowcount
            if inserted:
                db.executemany('INSERT INTO boards VALUES (?,?,?,?,?,?,?,?,?)', rows)
            db.execute('DELETE FROM pipeline_pending WHERE id=?', (match_id,))
        # Compatibility coverage receipt; detailed commit is independently durable.
        super().ingest_match(payload)
        return bool(inserted)

    def compositions(self) -> list[dict[str, Any]]:
        with self._connection() as db:
            return [dict(row) for row in db.execute('''SELECT patch,queue,set_number,comp,
                COUNT(*) AS sample, COUNT(DISTINCT match_id) AS matches,
                AVG(placement<=4) AS top4_rate, AVG(placement=1) AS win_rate,
                AVG(placement) AS average_placement FROM boards
                GROUP BY patch,queue,set_number,comp ORDER BY sample DESC LIMIT 500''')]

    def read_stats(self) -> dict[str, Any]:
        from service.meta import build_meta
        with self._connection() as db:
            pending = db.execute('SELECT COUNT(*) FROM pipeline_pending').fetchone()[0]
            quarantined = db.execute('SELECT COUNT(*) FROM pipeline_quarantine').fetchone()[0]
            matches = db.execute('SELECT COUNT(*) FROM detail_matches').fetchone()[0]
            boards = db.execute('SELECT COUNT(*) FROM boards').fetchone()[0]
            status = db.execute("SELECT value FROM pipeline_state WHERE key='status'").fetchone()
            last = db.execute('SELECT MAX(ingested_at) FROM matches').fetchone()[0]
        return {'sample_basis': 'all lobby boards discovered through observed Platinum VN seeds; exact unit multiset',
                'match_count': matches, 'board_count': boards, 'last_ingested_at': last,
                'collector': json.loads(status[0]) if status else {'state': 'starting'},
                'source': 'https://tft.myo-manw.cloud',
                'pending_matches': pending, 'quarantined_matches': quarantined,
                'rank_at_match_time': 'unknown', 'compositions': self.compositions(), 'meta': build_meta(self)}


class Pipeline:
    def __init__(self, store: CompositionStore, key: str) -> None:
        self.store, self.key = store, key
        self.budget = RateBudget(store)

    def status(self, state: str, **details: str | float | int) -> None:
        value = {'state': state, 'updated_at': time.time(), **details}
        with self.store._connection() as db:
            db.execute("INSERT OR REPLACE INTO pipeline_state VALUES ('status',?)", (json.dumps(value),))
        LOG.info('%s %s', state, json.dumps(details))

    async def process_pending(self) -> bool:
        with self.store._connection() as db:
            pending = db.execute('SELECT id FROM pipeline_pending ORDER BY rowid LIMIT 1').fetchone()
        if pending is None:
            return False
        match_id = pending[0]
        try:
            payload = await self.get('sea', '/tft/match/v1/matches/' + quote(match_id, safe=''))
            if (not isinstance(payload, dict) or not isinstance(payload.get('metadata'), dict)
                    or payload['metadata'].get('match_id') != match_id):
                raise ValueError('match identity mismatch')
            self.store.ingest_match(payload)
        except ValueError:
            with self.store._connection() as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('INSERT OR REPLACE INTO pipeline_quarantine VALUES (?,?,?)',
                           (match_id, 'invalid_match_dto', time.time()))
                db.execute('DELETE FROM pipeline_pending WHERE id=?', (match_id,))
        except (RiotError, OSError) as error:
            # Rotate transient failures without losing durable work.
            with self.store._connection() as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('DELETE FROM pipeline_pending WHERE id=?', (match_id,))
                if isinstance(error, UpstreamStatusError) and error.status == 404:
                    db.execute('INSERT OR REPLACE INTO pipeline_quarantine VALUES (?,?,?)',
                               (match_id, 'match_not_found', time.time()))
                    return True
                db.execute('INSERT OR IGNORE INTO pipeline_pending VALUES (?)', (match_id,))
            raise
        return True

    async def get(self, host: str, path: str) -> Any:
        method = 'league' if host == 'vn2' else ('history' if '/by-puuid/' in path else 'detail')
        while True:
            if shutil.disk_usage(self.store.database_path.parent).free < 2 * 1024**3:
                raise RuntimeError('disk reserve reached; no data deleted')
            delay = self.budget.reserve(host, method)
            if delay:
                self.status('rate_limit_wait', host=host, retry_at=time.time() + delay)
                await asyncio.sleep(min(delay, 60))
                continue
            response = await _transport(f'https://{host}.api.riotgames.com{path}', self.key)
            self.budget.observe(host, method, response)
            if response.status == 429:
                self.status('upstream_rate_limit', host=host, http_status=429)
                continue
            if response.status in (401, 403):
                raise PermissionError(f'upstream HTTP {response.status}; update server key or access')
            if response.status != 200:
                raise UpstreamStatusError(response.status)
            self.status('collecting', host=host, method=method, http_status=200)
            return json.loads(response.body)

    async def step(self) -> None:
        if await self.process_pending():
            return
        with self.store._connection() as db:
            seed = db.execute('SELECT puuid FROM pipeline_seeds WHERE next_scan<=? ORDER BY next_scan,rowid LIMIT 1',
                              (time.time(),)).fetchone()
        if seed:
            ids = await self.get('sea', '/tft/match/v1/matches/by-puuid/' + quote(seed[0], safe='')
                                 + '/ids?' + urlencode({'start': 0, 'count': 20}))
            self.store.enqueue_matches(ids)
            with self.store._connection() as db:
                db.execute('UPDATE pipeline_seeds SET next_scan=? WHERE puuid=?', (time.time() + 21600, seed[0]))
            return
        with self.store._connection() as db:
            row = db.execute("SELECT value FROM pipeline_state WHERE key='cursor'").fetchone()
            sweep = db.execute("SELECT value FROM pipeline_state WHERE key='next_sweep'").fetchone()
        if sweep and float(sweep[0]) > time.time():
            self.status('idle', retry_at=float(sweep[0]))
            await asyncio.sleep(min(60, float(sweep[0]) - time.time()))
            return
        division, page = json.loads(row[0]) if row else [0, 1]
        entries = await self.get('vn2', f'/tft/league/v1/entries/PLATINUM/{("I", "II", "III", "IV")[division]}?page={page}')
        if not isinstance(entries, list) or any(not isinstance(e, dict) or not isinstance(e.get('puuid'), str)
                                               or not e['puuid'] for e in entries):
            raise ValueError('invalid league identity DTO')
        cursor = [division, page + 1] if entries else [(division + 1) % 4, 1]
        with self.store._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.executemany('''INSERT INTO pipeline_seeds(puuid,division,observed) VALUES (?,?,?)
                ON CONFLICT(puuid) DO UPDATE SET division=excluded.division,observed=excluded.observed''',
                           [(entry['puuid'], ('I','II','III','IV')[division], time.time()) for entry in entries])
            db.execute("INSERT OR REPLACE INTO pipeline_state VALUES ('cursor',?)", (json.dumps(cursor),))
            if not entries and cursor == [0, 1]:
                db.execute("INSERT OR REPLACE INTO pipeline_state VALUES ('next_sweep',?)", (str(time.time() + 21600),))

    async def run(self) -> None:
        failures = 0
        while True:
            try:
                await self.step()
                failures = 0
            except PermissionError:
                self.status('auth_error')
                raise
            except (RiotError, ValueError, OSError) as error:
                failures += 1
                delay = min(120, 2 ** min(failures, 7))
                self.status('retrying', error_type=type(error).__name__, retry_at=time.time() + delay)
                await asyncio.sleep(delay)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--routes-reviewed', action='store_true')
    args = parser.parse_args()
    if not args.routes_reviewed:
        parser.error('review official routing/DTO evidence before enabling requests')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    key_file = os.environ.get('RIOT_API_KEY_FILE')
    key = Path(key_file).read_text().strip() if key_file else os.environ.get('RIOT_API_KEY', '')
    if not key or any(ord(c) < 32 for c in key):
        parser.error('fresh RIOT_API_KEY required from environment')
    store = CompositionStore(Path(os.environ.get('MYOTFT_DATABASE', './data/myotft.sqlite3')))
    # A nonblocking OS lock rejects a second live pipeline; rate state survives releases.
    with store.database_path.with_suffix('.collector.lock').open('a+b') as lease:
        if os.name == 'nt':
            import msvcrt
            lease.write(b'0')
            lease.flush()
            lease.seek(0)
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            asyncio.run(Pipeline(store, key).run())
        except PermissionError:
            raise SystemExit(78) from None


if __name__ == '__main__':
    main()
