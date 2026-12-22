"""Unverified VN routing candidate. No requests occur on import/construction."""
from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from service.collector import PROCESS_LIMITER
from service.riot_limits import SlidingWindowLimiter, retry_after_seconds


class RiotError(RuntimeError):
    """Sanitized upstream failure; contains neither key nor player identifiers."""


@dataclass(frozen=True)
class Response:
    status: int
    headers: Mapping[str, str]
    body: bytes


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        return None


def _get(url: str, key: str) -> Response:
    request = Request(url, headers={"X-Riot-Token": key, "Accept": "application/json"})
    try:
        with build_opener(_NoRedirect()).open(request, timeout=20) as response:
            body = response.read(4 * 1024 * 1024 + 1)
            if len(body) > 4 * 1024 * 1024:
                raise RiotError("upstream response too large")
            return Response(response.status, dict(response.headers.items()), body)
    except HTTPError as error:
        with error:
            return Response(error.code, dict(error.headers.items()), b"")
    except OSError:
        raise RiotError("upstream transport failed") from None


async def _transport(url: str, key: str) -> Response:
    from service.riot_http import curl_get
    return await asyncio.to_thread(curl_get, url, key)


class ExperimentalRiotVN:
    """Candidate sea match routing; operator must independently confirm it.

    Every call acquires the process limiter. Collector.step also reserves a
    slot: that combination is conservative (double accounting), never bypasses
    pacing. One request only; durable Collector owns retries.
    """

    def __init__(self, key: str, *, confirmed: bool = False,
                 transport: Callable[[str, str], Awaitable[Response]] = _transport,
                 limiter: SlidingWindowLimiter = PROCESS_LIMITER) -> None:
        if not confirmed or not key.strip() or any(ord(c) < 32 for c in key):
            raise ValueError("key and explicit experimental routing confirmation required")
        self._key = key
        self._transport = transport
        self._limiter = limiter

    @classmethod
    def from_env(cls) -> ExperimentalRiotVN:
        return cls(os.environ.get("RIOT_API_KEY", ""),
                   confirmed=os.environ.get("MYOTFT_EXPERIMENTAL_ROUTING_CONFIRMED") == "1")

    async def fetch_match(self, match_id: str) -> dict[str, Any]:
        if re.fullmatch(r"VN2_[0-9]+", match_id) is None:
            raise ValueError("expected VN2 match identifier")
        await self._limiter.acquire()
        response = await self._transport(
            "https://sea.api.riotgames.com/tft/match/v1/matches/" + match_id, self._key)
        if response.status == 429:
            headers = {k.lower(): v for k, v in response.headers.items()}
            delay = retry_after_seconds(headers.get("retry-after"))
            await self._limiter.defer(120.0 if delay is None else delay)
        if response.status != 200:
            raise RiotError(f"upstream HTTP {response.status}")
        try:
            payload = json.loads(response.body)
        except (ValueError, UnicodeError):
            raise RiotError("invalid upstream JSON") from None
        if (not isinstance(payload, dict) or not isinstance(payload.get("metadata"), dict)
                or payload["metadata"].get("match_id") != match_id
                or not isinstance(payload.get("info"), dict)):
            raise RiotError("upstream match identity or envelope mismatch")
        return payload
