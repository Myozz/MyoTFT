"""Private durable collection primitives. Live Riot adapter remains evidence-gated."""
from __future__ import annotations

import asyncio
import atexit
import os
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from time import time
from typing import Any, BinaryIO

from service.private_service import StatsStore, _string_field
from service.riot_limits import SlidingWindowLimiter


class VerifiedAdapterRequired(RuntimeError):
    """Official routes, routing and DTO evidence is required before live use."""


class CollectorBusy(RuntimeError):
    """Only one collector process and one active step are supported."""


class _ProcessLease:
    """OS-held lifetime lock with a durable, fail-closed restart sentinel.

    No elapsed downtime proves an unknown 429 cooldown has expired. Existing
    lock files therefore require explicit operator investigation before reuse.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._file: BinaryIO | None = None
        self._pid: int | None = None

    def acquire(self) -> None:
        if self._file is not None:
            if self._pid != os.getpid():
                raise CollectorBusy("forked collector must use a fresh process")
            return
        try:
            descriptor = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as error:
            raise CollectorBusy(
                "collector restart blocked: rate/cooldown state is unknown; "
                "operator recovery required (no automatic timeout)"
            ) from error
        handle = os.fdopen(descriptor, "r+b")
        try:
            if os.name == "nt":
                import msvcrt

                # Reserve a byte for the Windows lifetime lock.
                if os.fstat(handle.fileno()).st_size == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            # Persist before ownership is granted or any request can start.
            # Never clear on close: clean exit also loses in-memory cooldowns.
            handle.seek(0)
            handle.write(b"rate-state-unknown; restart-blocked\n")
            handle.flush()
            os.fsync(handle.fileno())
            if os.name != "nt":
                # Persist creation of the sentinel's directory entry as well.
                parent = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(parent)
                finally:
                    os.close(parent)
        except OSError as error:
            handle.close()
            raise CollectorBusy("collector lease lock or sentinel durability failed") from error
        except BaseException:
            handle.close()
            raise
        self._file = handle
        self._pid = os.getpid()

    def close(self) -> None:
        if self._file is not None:
            self._file.close()  # OS releases the lock, including on process exit.
            self._file = None
            self._pid = None


# Fixed per OS account, independent of database path and current working directory.
# Acquire lazily: importing the module does not create a file or claim ownership.
_PROCESS_LEASE = _ProcessLease(Path.home() / ".myotft-collector.lock")
atexit.register(_PROCESS_LEASE.close)
_STEP_LOCK = threading.Lock()
PROCESS_LIMITER = SlidingWindowLimiter()
MAX_ATTEMPTS = 3
FETCH_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class PlayerMatches:
    """One player's match history plus a stable rank snapshot time, not match rank."""

    player_id: str
    observed_at: str
    match_ids: list[str]


class CollectionQueue:
    """Single-process queue; identifiers remain private in the service database."""

    def __init__(self, database_path: Path) -> None:
        self.store = StatsStore(database_path)
        with self.store._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("CREATE TABLE IF NOT EXISTS collector_cursor (division TEXT PRIMARY KEY, cursor TEXT NOT NULL)")
            connection.execute("CREATE TABLE IF NOT EXISTS collector_queue (match_id TEXT PRIMARY KEY, done INTEGER NOT NULL DEFAULT 0)")
            columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(collector_queue)")}
            if "attempts" not in columns:
                connection.execute("ALTER TABLE collector_queue ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
            if "next_attempt_at" not in columns:
                connection.execute("ALTER TABLE collector_queue ADD COLUMN next_attempt_at REAL NOT NULL DEFAULT 0")
            connection.execute("""CREATE TABLE IF NOT EXISTS collector_observations (
                match_id TEXT NOT NULL, player_id TEXT NOT NULL, observed_at TEXT NOT NULL,
                tier TEXT NOT NULL CHECK(tier='PLATINUM'), division TEXT NOT NULL,
                PRIMARY KEY(match_id, player_id, observed_at))""")
            connection.execute("""CREATE INDEX IF NOT EXISTS collector_player_snapshot
                ON collector_observations(player_id, observed_at)""")

    def cursor(self, division: str) -> str | None:
        with self.store._connection() as connection:
            row = connection.execute("SELECT cursor FROM collector_cursor WHERE division=?", (division,)).fetchone()
            return None if row is None else str(row[0])

    def record_page(self, division: str, page: int, next_cursor: str,
                    match_ids: list[str], player_id: str, observed_at: str) -> None:
        """Compatibility entry for ONE player's history, never a league-page union.

        For a league page containing several players, use record_player_page.
        """
        self.record_player_page(division, page, next_cursor,
                                [PlayerMatches(player_id, observed_at, match_ids)])

    def record_player_page(self, division: str, page: int, next_cursor: str,
                           players: list[PlayerMatches]) -> None:
        """Atomically persist a complete page with explicit player/history mapping.

        Caller supplies verified VN PLATINUM provenance and a stable observed_at
        on replay. This boundary cannot verify upstream identity or routing.
        page is local validation, not an assumed Riot query field. A row is a
        match/snapshot association, not an additional player or ranked match.
        """
        if division not in ("I", "II", "III", "IV") or type(page) is not int or page < 1:
            raise ValueError("invalid platinum page")
        _string_field(next_cursor, "cursor", 256)
        for player in players:
            _string_field(player.player_id, "player id", 256)
            _string_field(player.observed_at, "observation time", 256)
            for match_id in player.match_ids:
                _string_field(match_id, "match id", 128)
        with self.store._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for player in players:
                conflict = connection.execute("""SELECT 1 FROM collector_observations
                    WHERE player_id=? AND observed_at=? AND division<>? LIMIT 1""",
                    (player.player_id, player.observed_at, division)).fetchone()
                if conflict is not None:
                    raise ValueError("conflicting rank for the same player observation")
                for match_id in player.match_ids:
                    connection.execute("INSERT OR IGNORE INTO collector_queue(match_id) VALUES (?)", (match_id,))
                    connection.execute("INSERT OR IGNORE INTO collector_observations VALUES (?, ?, ?, 'PLATINUM', ?)",
                                       (match_id, player.player_id, player.observed_at, division))
            connection.execute("INSERT OR REPLACE INTO collector_cursor VALUES (?, ?)", (division, next_cursor))

    def pending(self) -> list[str]:
        with self.store._connection() as connection:
            return [str(row[0]) for row in connection.execute(
                """SELECT match_id FROM collector_queue
                WHERE done=0 AND attempts<? AND next_attempt_at<=?
                ORDER BY attempts, rowid LIMIT 100""", (MAX_ATTEMPTS, time()))]

    def recover_ingested(self) -> int:
        """Ack at most 100 committed matches, independent of retry eligibility.

        matches is the durable commit receipt; no network, payload replay or
        retry-budget reset is needed. Repeated recovery is idempotent.
        """
        with self.store._connection() as connection:
            cursor = connection.execute("""UPDATE collector_queue SET done=1
                WHERE match_id IN (
                    SELECT q.match_id FROM collector_queue AS q
                    JOIN matches AS m ON m.match_id=q.match_id
                    WHERE q.done=0 ORDER BY q.rowid LIMIT 100)""")
            return cursor.rowcount


class Collector:
    def __init__(self, queue: CollectionQueue,
                 fetch_match: Callable[[str], Awaitable[Any]]) -> None:
        self.queue = queue
        self.fetch_match = fetch_match

    async def step(self) -> bool:
        """Recover one bounded ack batch or attempt one eligible item.

        fetch_match performs ONE request; internal retries must also acquire the
        same PROCESS_LIMITER and honor shared 429 cooldowns. Live use stays gated.
        Adapter/item failures back off and exhaust after three durable attempts.
        Cancellation propagates without ack. Storage failures propagate. A crash
        after ingest is recovered from the durable matches table, even when the
        final retry was consumed. Local recovery precedes the restart/network gate.
        """
        if not _STEP_LOCK.acquire(blocking=False):
            raise CollectorBusy("another collector step is active")
        try:
            if self.queue.recover_ingested():
                return True
            _PROCESS_LEASE.acquire()
            pending = self.queue.pending()
            if not pending:
                return False
            match_id = pending[0]
            await PROCESS_LIMITER.acquire()
            # Reserve before I/O: process death/cancellation cannot reset retries.
            with self.queue.store._connection() as connection:
                connection.execute("""UPDATE collector_queue SET attempts=attempts+1,
                    next_attempt_at=? WHERE match_id=?""",
                    (time() + FETCH_TIMEOUT_SECONDS + 60, match_id))
                row = connection.execute("SELECT attempts FROM collector_queue WHERE match_id=?", (match_id,)).fetchone()
                attempt = int(row[0])
            try:
                payload = await asyncio.wait_for(self.fetch_match(match_id), FETCH_TIMEOUT_SECONDS)
            except VerifiedAdapterRequired:
                # Configuration gate is not a failed match; leave work untouched.
                with self.queue.store._connection() as connection:
                    connection.execute("""UPDATE collector_queue SET attempts=attempts-1,
                        next_attempt_at=0 WHERE match_id=?""", (match_id,))
                raise
            except Exception:
                # Untrusted adapter boundary: do not persist/log exception text,
                # which may contain request URLs, tokens or player identifiers.
                self._retry_later(match_id, attempt)
                return True
            try:
                if not isinstance(payload, dict) or not isinstance(payload.get("metadata"), dict) or payload["metadata"].get("match_id") != match_id:
                    raise ValueError("match identity mismatch")
                self.queue.store.ingest_match(payload)
            except ValueError:
                self._retry_later(match_id, attempt)
                return True
            with self.queue.store._connection() as connection:
                connection.execute("UPDATE collector_queue SET done=1 WHERE match_id=?", (match_id,))
            return True
        finally:
            _STEP_LOCK.release()

    def _retry_later(self, match_id: str, attempt: int) -> None:
        with self.queue.store._connection() as connection:
            connection.execute("UPDATE collector_queue SET next_attempt_at=? WHERE match_id=?",
                               (time() + min(60, 2**attempt), match_id))


async def riot_match_adapter(match_id: str) -> Any:
    raise VerifiedAdapterRequired("Riot VN routes and DTOs have not been verified; live collection disabled")
