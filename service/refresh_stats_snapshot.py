"""Build the public aggregate snapshot outside the API process."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

MAX_SNAPSHOT_BYTES = 4 * 1024 * 1024


@contextmanager
def _exclusive_lock(lock_path: Path) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise BlockingIOError("snapshot refresh already running") from error
        else:
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise BlockingIOError("snapshot refresh already running") from error
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)


def refresh_snapshot(snapshot_path: Path, source: Callable[[], dict]) -> None:
    """Compute and atomically replace a snapshot, preserving the old file on error."""
    snapshot_path = Path(snapshot_path)
    with _exclusive_lock(snapshot_path.with_name(snapshot_path.name + ".lock")):
        value = source()
        if not isinstance(value, dict):
            raise ValueError("snapshot source must return an object")
        encoded = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(encoded) > MAX_SNAPSHOT_BYTES:
            raise ValueError("snapshot exceeds maximum size")
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=snapshot_path.parent, prefix=f".{snapshot_path.name}.", delete=False
            ) as file:
                temporary = file.name
                file.write(encoded)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, snapshot_path)
            temporary = None
        finally:
            if temporary:
                Path(temporary).unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh the MyoTFT public stats snapshot")
    parser.add_argument("--database", type=Path, default=Path(os.environ.get("MYOTFT_DATABASE", "./data/myotft.sqlite3")))
    parser.add_argument("--snapshot", type=Path)
    args = parser.parse_args()
    from service.pipeline import CompositionStore

    snapshot = args.snapshot or args.database.parent / "stats-snapshot.json"
    store = CompositionStore(args.database)
    from service.meta import decorate_meta_snapshot

    refresh_snapshot(snapshot, lambda: decorate_meta_snapshot(store.read_stats()))


if __name__ == "__main__":
    main()
