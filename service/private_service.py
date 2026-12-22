"""Small standard-library HTTP and SQLite boundary for privately collected TFT matches."""

from __future__ import annotations

import hmac
import ipaddress
import json
import os
import sqlite3
import socket
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

MAX_BODY_BYTES = 4 * 1024 * 1024
MAX_CONNECTIONS = 16
HEADER_TIMEOUT_SECONDS = 5.0
BODY_TIMEOUT_SECONDS = 10.0
SQLITE_MAX_INTEGER = 2**63 - 1
CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7",
))


def validate_bind_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.is_unspecified or address.is_multicast or address.is_link_local or address.is_reserved:
        # IPv6 loopback is classified as reserved by ipaddress.
        return address.is_loopback
    return address.is_loopback or address in CGNAT_NETWORK or any(address in network for network in PRIVATE_NETWORKS)


def is_authorized(expected: str, provided: str | None) -> bool:
    return provided is not None and provided.isascii() and hmac.compare_digest(expected, provided)


def _required_secret(env_name: str) -> str:
    value = os.environ.get(env_name, "")
    if len(value) < 32:
        raise ValueError(f"{env_name} must be set to at least 32 characters")
    return value


@dataclass(frozen=True)
class ServiceConfig:
    database_path: Path
    bind_host: str
    port: int
    read_token: str
    ingest_token: str
    public_stats: bool = False
    background_stats: bool = False

    @classmethod
    def from_env(cls) -> ServiceConfig:
        host = os.environ.get("MYOTFT_BIND_HOST", "127.0.0.1")
        if not validate_bind_host(host):
            raise ValueError("MYOTFT_BIND_HOST must be loopback or a private-network address")
        port_text = os.environ.get("MYOTFT_PORT", "8787")
        try:
            port = int(port_text)
        except ValueError as error:
            raise ValueError("MYOTFT_PORT must be an integer from 1 to 65535") from error
        if not 1 <= port <= 65535:
            raise ValueError("MYOTFT_PORT must be an integer from 1 to 65535")
        read_token = _required_secret("MYOTFT_READ_TOKEN")
        ingest_token = _required_secret("MYOTFT_INGEST_TOKEN")
        if hmac.compare_digest(read_token, ingest_token):
            raise ValueError("MYOTFT_READ_TOKEN and MYOTFT_INGEST_TOKEN must differ")
        database_path = Path(os.environ.get("MYOTFT_DATABASE", "./data/myotft.sqlite3"))
        return cls(database_path, host, port, read_token, ingest_token,
                   public_stats=os.environ.get('MYOTFT_PUBLIC_STATS') == '1',
                   background_stats=os.environ.get('MYOTFT_BACKGROUND_STATS') == '1')


class SnapshotCache:
    """Load the last valid aggregate; computation happens in a separate job."""

    def __init__(self, source: Callable[[], dict[str, Any]] | None = None, *, seconds: float = 30,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.source, self.seconds, self.clock = source, seconds, clock
        self._lock = threading.Lock()
        self._value: dict[str, Any] | None = None

    def read_ready(self) -> dict[str, Any] | None:
        with self._lock:
            return self._value

    def start(self, snapshot_path: Path) -> None:
        from service.meta import decorate_meta_snapshot
        try:
            with snapshot_path.open('rb') as file:
                data = file.read(4 * 1024 * 1024 + 1)
            if len(data) <= 4 * 1024 * 1024:
                value = json.loads(data)
                if isinstance(value, dict):
                    with self._lock:
                        self._value = decorate_meta_snapshot(value)
        except (OSError, ValueError):
            pass

    def close(self) -> None:
        return

    def read(self) -> dict[str, Any]:
        value = self.read_ready()
        if value is None:
            raise LookupError('aggregate snapshot is unavailable')
        return value


def _string_field(value: Any, field: str, max_length: int) -> str:
    if not isinstance(value, str) or not value or len(value) > max_length:
        raise ValueError(f"invalid {field}")
    if any(ord(character) < 32 for character in value):
        raise ValueError(f"invalid {field}")
    return value


def validate_match(payload: Any) -> tuple[str, int, str, int, list[int]]:
    if not isinstance(payload, dict):
        raise ValueError("match must be an object")
    metadata = payload.get("metadata")
    info = payload.get("info")
    if not isinstance(metadata, dict) or not isinstance(info, dict):
        raise ValueError("match metadata and info are required")
    match_id = _string_field(metadata.get("match_id"), "match id", 128)
    played_at_ms = info.get("game_datetime")
    queue_id = info.get("queue_id")
    if isinstance(played_at_ms, bool) or not isinstance(played_at_ms, int) or not 1 <= played_at_ms <= SQLITE_MAX_INTEGER:
        raise ValueError("invalid game datetime")
    if isinstance(queue_id, bool) or not isinstance(queue_id, int) or not 0 <= queue_id <= SQLITE_MAX_INTEGER:
        raise ValueError("invalid queue id")
    game_version = _string_field(info.get("game_version"), "game version", 80)
    participants = info.get("participants")
    if not isinstance(participants, list) or len(participants) != 8:
        raise ValueError("a complete eight-placement match is required")
    placements: list[int] = []
    for participant in participants:
        if not isinstance(participant, dict):
            raise ValueError("invalid participant")
        placement = participant.get("placement")
        if isinstance(placement, bool) or not isinstance(placement, int):
            raise ValueError("invalid placement")
        placements.append(placement)
    if sorted(placements) != list(range(1, 9)):
        raise ValueError("placements must contain each position from 1 through 8 once")
    return match_id, played_at_ms, game_version, queue_id, placements


class StatsStore:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS matches (
                    match_id TEXT PRIMARY KEY,
                    played_at_ms INTEGER NOT NULL,
                    game_version TEXT NOT NULL,
                    queue_id INTEGER NOT NULL,
                    placements_json TEXT NOT NULL,
                    ingested_at TEXT NOT NULL
                )
                """
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA busy_timeout=10000")
        except BaseException:
            connection.close()
            raise
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def ingest_match(self, payload: Any) -> bool:
        match_id, played_at_ms, game_version, queue_id, placements = validate_match(payload)
        ingested_at = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            cursor = connection.execute(
                """INSERT OR IGNORE INTO matches
                   (match_id, played_at_ms, game_version, queue_id, placements_json, ingested_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (match_id, played_at_ms, game_version, queue_id, json.dumps(placements), ingested_at),
            )
            return cursor.rowcount == 1

    def read_stats(self) -> dict[str, Any]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT game_version, queue_id, placements_json FROM matches"
            ).fetchall()
        groups: dict[tuple[str, int], dict[str, Any]] = defaultdict(
            lambda: {"match_count": 0, "placement_count": 0}
        )
        for row in rows:
            sample = groups[(row["game_version"], row["queue_id"])]
            placements = json.loads(row["placements_json"])
            sample["match_count"] += 1
            sample["placement_count"] += len(placements)
        samples: list[dict[str, Any]] = []
        for (patch, queue_id), sample in sorted(groups.items()):
            count = sample["placement_count"]
            samples.append(
                {
                    "patch": patch,
                    "queue_id": queue_id,
                    "match_count": sample["match_count"],
                    "placement_count": count,
                }
            )
        return {
            "sample_basis": "collection coverage only; not meta or player performance",
            "rank_at_match_time": "not collected",
            "metrics": {},
            "samples": samples,
        }


def _send_json(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


class BoundedHTTPServer(ThreadingHTTPServer):
    request_queue_size = MAX_CONNECTIONS

    def __init__(self, server_address: tuple[str, int], handler: type[BaseHTTPRequestHandler]) -> None:
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.stats_cache: SnapshotCache | None = None
        if ":" in server_address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(server_address, handler)

    def server_close(self) -> None:
        if self.stats_cache:
            self.stats_cache.close()
        super().server_close()

    def process_request(self, request: socket.socket, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request: socket.socket, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def create_server(config: ServiceConfig, store: StatsStore) -> ThreadingHTTPServer:
    if not validate_bind_host(config.bind_host):
        raise ValueError("invalid bind address")
    stats_cache = SnapshotCache()

    class PrivateHandler(BaseHTTPRequestHandler):
        server_version = "MyoTFTPrivate/1"

        def end_headers(self) -> None:
            origin = self.headers.get('Origin')
            if origin in {'tauri://localhost', 'http://tauri.localhost', 'https://tauri.localhost',
                          'http://127.0.0.1:1420', 'https://tft.myo-manw.cloud'}:
                self.send_header('Access-Control-Allow-Origin', origin)
                self.send_header('Vary', 'Origin')
                self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
                self.send_header('Access-Control-Allow-Headers', 'Authorization')
            super().end_headers()

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header('Content-Length', '0')
            self.end_headers()

        def setup(self) -> None:
            super().setup()
            self._deadline_lock = threading.Lock()
            self._deadline_generation = 0
            self._deadline: threading.Timer | None = None
            self._set_deadline(HEADER_TIMEOUT_SECONDS)

        def _set_deadline(self, seconds: float) -> None:
            with self._deadline_lock:
                self._deadline_generation += 1
                generation = self._deadline_generation
                if self._deadline is not None:
                    self._deadline.cancel()

                def expire() -> None:
                    with self._deadline_lock:
                        if generation != self._deadline_generation:
                            return
                        try:
                            self.connection.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass

                self.connection.settimeout(seconds)
                self._deadline = threading.Timer(seconds, expire)
                self._deadline.daemon = True
                self._deadline.start()

        def parse_request(self) -> bool:
            parsed = super().parse_request()
            if parsed:
                self.close_connection = True
                self._set_deadline(BODY_TIMEOUT_SECONDS)
            return parsed

        def finish(self) -> None:
            try:
                super().finish()
            finally:
                with self._deadline_lock:
                    self._deadline_generation += 1
                    if self._deadline is not None:
                        self._deadline.cancel()

        def log_message(self, _format: str, *_args: Any) -> None:
            return

        def _token(self) -> str | None:
            authorization = self.headers.get("Authorization", "")
            scheme, separator, token = authorization.partition(" ")
            if not separator or scheme.lower() != "bearer" or not token:
                return None
            return token

        def _read_body(self) -> bytes | None:
            if self.headers.get("Transfer-Encoding") is not None or len(self.headers.get_all("Content-Length", [])) != 1:
                return None
            raw_length = self.headers.get("Content-Length", "")
            try:
                length = int(raw_length)
            except ValueError:
                return None
            if length < 1 or length > MAX_BODY_BYTES:
                return None
            try:
                body = self.rfile.read(length)
            except (TimeoutError, OSError):
                return None
            return body if len(body) == length else None

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            public_read = config.public_stats and path == '/v1/stats'
            if not public_read and not is_authorized(config.read_token, self._token()):
                _send_json(self, 401, {"error": "unauthorized"})
                return
            if path == "/health":
                _send_json(self, 200, {"status": "ok"})
            elif path == "/v1/stats":
                if public_read:
                    snapshot = stats_cache.read_ready()
                    if snapshot is None:
                        _send_json(self, 503, {'error': 'aggregate snapshot unavailable; retry shortly'})
                    else:
                        _send_json(self, 200, snapshot)
                else:
                    _send_json(self, 200, store.read_stats())
            else:
                _send_json(self, 404, {"error": "not found"})

        def do_POST(self) -> None:
            if urlsplit(self.path).path != "/internal/matches":
                _send_json(self, 404, {"error": "not found"})
                return
            if not is_authorized(config.ingest_token, self._token()):
                _send_json(self, 401, {"error": "unauthorized"})
                return
            body = self._read_body()
            if body is None:
                _send_json(self, 413, {"error": "invalid request size"})
                return
            try:
                inserted = store.ingest_match(json.loads(body))
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
                _send_json(self, 400, {"error": "invalid match payload"})
                return
            _send_json(self, 201 if inserted else 200, {"inserted": inserted})

    server = BoundedHTTPServer((config.bind_host, config.port), PrivateHandler)
    if config.public_stats:
        server.stats_cache = stats_cache
        stats_cache.start(config.database_path.parent / 'stats-snapshot.json')
    return server


def main() -> None:
    config = ServiceConfig.from_env()
    if os.environ.get('MYOTFT_COMPOSITION_STATS') == '1':
        from service.pipeline import CompositionStore

        store = CompositionStore(config.database_path)
    else:
        store = StatsStore(config.database_path)
    server = create_server(config, store)
    print(f"MyoTFT private service listening on {config.bind_host}:{config.port}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
