"""Shared nullable envelope for editorial crawls and observed match aggregates."""
from __future__ import annotations

from typing import Any


def meta_record(*, record_id: str, kind: str, provider: str, url: str | None,
                set_number: int | None, patch: str | None,
                units: list[dict[str, Any]] | None = None,
                traits: Any = None, augments: Any = None,
                stages: dict[str, Any] | None = None, items: Any = None,
                unlocks: Any = None, editorial: Any = None,
                metrics: Any = None, provenance: dict[str, Any] | None = None,
                fetched_at: str | None = None) -> dict[str, Any]:
    """Return one stable shape; absent evidence is represented by null."""
    return {
        'schema_version': 'meta-record-v1', 'record_id': record_id, 'kind': kind,
        'source': {'provider': provider, 'url': url, 'fetched_at': fetched_at},
        'patch': patch, 'set': set_number, 'units': units,
        'traits': traits, 'augments': augments,
        'stages': stages or {'early': None, 'mid': None, 'late': None},
        'items': items, 'unlocks': unlocks, 'editorial': editorial,
        'metrics': metrics, 'provenance': provenance or {},
    }
