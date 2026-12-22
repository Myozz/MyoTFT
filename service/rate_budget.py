"""Transactional rolling request budgets and provider cooldowns, persisted in SQLite."""
from __future__ import annotations

import json
import math
import sqlite3
import time
from typing import TYPE_CHECKING

from service.riot_limits import retry_after_seconds

if TYPE_CHECKING:
    from service.pipeline import CompositionStore
    from service.riot_experimental import Response


def _windows(value: str) -> list[tuple[int, float]]:
    try:
        result = [(int(count), float(seconds)) for count, seconds in
                  (pair.split(':') for pair in value.split(','))]
    except (ValueError, TypeError):
        return []
    return [(count, seconds) for count, seconds in result
            if count > 0 and math.isfinite(seconds) and 0 < seconds <= 86400]


class RateBudget:
    def __init__(self, store: CompositionStore) -> None:
        self.store = store
        with store._connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS rate_hits(host TEXT,method TEXT,at REAL);
                CREATE INDEX IF NOT EXISTS rate_hits_time ON rate_hits(host,at);
                CREATE TABLE IF NOT EXISTS rate_rules(scope TEXT PRIMARY KEY,windows TEXT);
                CREATE TABLE IF NOT EXISTS rate_cooldowns(scope TEXT PRIMARY KEY,until REAL);
            ''')

    def reserve(self, host: str, method: str, *, now: float | None = None) -> float:
        now = time.time() if now is None else now
        scopes = [(host, [(20, 1.0), (100, 120.0)]), (host + ':' + method, [])]
        with self.store._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM rate_hits WHERE at<?', (now - 86400,))
            delay = 0.0
            for scope, defaults in scopes:
                cooldown = db.execute('SELECT until FROM rate_cooldowns WHERE scope=?', (scope,)).fetchone()
                if cooldown:
                    delay = max(delay, cooldown[0] - now)
                rule = db.execute('SELECT windows FROM rate_rules WHERE scope=?', (scope,)).fetchone()
                windows = json.loads(rule[0]) if rule else defaults
                for count, duration in windows:
                    if scope == host:
                        hits = db.execute('SELECT at FROM rate_hits WHERE host=? AND at>? ORDER BY at',
                                          (host, now - duration)).fetchall()
                    else:
                        hits = db.execute('SELECT at FROM rate_hits WHERE host=? AND method=? AND at>? ORDER BY at',
                                          (host, method, now - duration)).fetchall()
                    if len(hits) >= count:
                        delay = max(delay, hits[-count][0] + duration - now + 0.02)
            if delay <= 0:
                db.execute('INSERT INTO rate_hits VALUES (?,?,?)', (host, method, now))
        return max(0.0, delay)

    def observe(self, host: str, method: str, response: Response, *, now: float | None = None) -> None:
        now = time.time() if now is None else now
        headers = {key.lower(): value for key, value in response.headers.items()}
        with self.store._connection() as db:
            db.execute('BEGIN IMMEDIATE')
            for prefix, scope in [('app', host), ('method', host + ':' + method)]:
                rules = _windows(headers.get(f'x-{prefix}-rate-limit', ''))
                counts = dict((duration, count) for count, duration in
                              _windows(headers.get(f'x-{prefix}-rate-limit-count', '')))
                if rules:
                    db.execute('INSERT OR REPLACE INTO rate_rules VALUES (?,?)', (scope, json.dumps(rules)))
                    for maximum, duration in rules:
                        if counts.get(duration, 0) >= maximum:
                            query = 'SELECT COUNT(*) FROM rate_hits WHERE host=? AND at>?'
                            args: tuple[str | float, ...] = (host, now - duration)
                            if prefix == 'method':
                                query += ' AND method=?'
                                args += (method,)
                            if db.execute(query, args).fetchone()[0] < maximum:
                                self._defer(db, scope, now + duration + 0.05)
            if response.status == 429:
                seconds = retry_after_seconds(headers.get('retry-after'), now=now)
                self._defer(db, host, now + (120.0 if seconds is None else seconds) + 0.05)

    @staticmethod
    def _defer(db: sqlite3.Connection, scope: str, until: float) -> None:
        db.execute('''INSERT INTO rate_cooldowns VALUES (?,?) ON CONFLICT(scope)
                      DO UPDATE SET until=MAX(until,excluded.until)''', (scope, until))
