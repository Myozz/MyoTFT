"""Riot API request pacing and 429 retry helpers for a future verified adapter."""

from __future__ import annotations

import asyncio
import random
import math
from collections import deque
from collections.abc import Awaitable, Callable
from email.utils import parsedate_to_datetime
from time import monotonic, time
from typing import TypeVar

T = TypeVar("T")


class SlidingWindowLimiter:
    def __init__(self, per_second: int = 20, per_two_minutes: int = 100) -> None:
        if per_second < 1 or per_two_minutes < 1:
            raise ValueError("request limits must be positive")
        self.per_second = per_second
        self.per_two_minutes = per_two_minutes
        self._hits: deque[float] = deque()
        self._lock = asyncio.Lock()
        self._cooldown_until = 0.0

    async def defer(self, seconds: float) -> None:
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("cooldown must be finite and nonnegative")
        async with self._lock:
            self._cooldown_until = max(self._cooldown_until, monotonic() + seconds)

    async def acquire(self) -> None:
        while True:
            async with self._lock:
                now = monotonic()
                while self._hits and self._hits[0] <= now - 120:
                    self._hits.popleft()
                last_second_count = sum(hit > now - 1 for hit in self._hits)
                if now < self._cooldown_until:
                    delay = self._cooldown_until - now
                elif last_second_count < self.per_second and len(self._hits) < self.per_two_minutes:
                    self._hits.append(now)
                    return
                elif last_second_count >= self.per_second:
                    delay = max(0.001, self._hits[-self.per_second] + 1 - now)
                else:
                    delay = max(0.001, self._hits[0] + 120 - now)
            await asyncio.sleep(delay)


def retry_after_seconds(value: str | None, now: float | None = None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
        return seconds if math.isfinite(seconds) and seconds >= 0 else None
    except ValueError:
        try:
            timestamp = parsedate_to_datetime(value).timestamp()
            return max(0.0, timestamp - (time() if now is None else now))
        except (TypeError, ValueError, OverflowError):
            return None


async def request_with_429_retry(
    request: Callable[[], Awaitable[T]],
    limiter: SlidingWindowLimiter,
    *,
    max_attempts: int = 4,
    retry_after: Callable[[T], str | None],
    status_code: Callable[[T], int],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> T:
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    for attempt in range(max_attempts):
        await limiter.acquire()
        response = await request()
        status = status_code(response)
        if status != 429:
            return response
        delay = retry_after_seconds(retry_after(response))
        if delay is None:
            delay = min(60.0, 2**attempt + random.uniform(0, 0.25))
        await limiter.defer(delay)
        if attempt + 1 == max_attempts:
            return response
        await sleep(delay)
    raise AssertionError("unreachable")
