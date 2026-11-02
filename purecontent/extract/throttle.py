"""YouTube request resilience: min-interval throttle + 429 backoff (FR-015).

All YT-leaning calls in extract/ go through `call_with_retry`:
a shared per-process Throttle spaces requests out, and HTTP 429
gets exponential backoff with jitter up to max_retries.
"""

from __future__ import annotations

import logging
import random
import time
import urllib.error
from typing import Any, Callable, Iterator, TypeVar

log = logging.getLogger(__name__)

T = TypeVar("T")


def is_429(exc: BaseException) -> bool:
    """Recognize HTTP 429 — direct or nested in yt-dlp DownloadError."""
    chain = []
    cur: BaseException | None = exc
    while cur is not None:
        chain.append(cur)
        cur = getattr(cur, "__cause__", None) or getattr(cur, "exc_info", (None,))[0]
    for e in chain:
        if isinstance(e, urllib.error.HTTPError) and e.code == 429:
            return True
    return "429" in str(exc)[:200]


def backoff_delays(max_retries: int, base: float) -> Iterator[float]:
    """Pure delay sequence: base*2^i + jitter(0..base) per attempt."""
    for i in range(max_retries):
        yield base * (2 ** i) + random.uniform(0, base)


class Throttle:
    """Per-process minimum interval between outbound requests (FT-1)."""

    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self._last: float = 0.0

    def wait(self) -> None:
        gap = self.min_interval - (time.monotonic() - self._last)
        if gap > 0:
            time.sleep(gap)
        self._last = time.monotonic()


_THROTTLE: Throttle | None = None


def _throttle(config) -> Throttle:
    global _THROTTLE
    if _THROTTLE is None or _THROTTLE.min_interval != config.yt_min_interval:
        _THROTTLE = Throttle(config.yt_min_interval)
    return _THROTTLE


def call_with_retry(
    fn: Callable[[], T],
    config,
    what: str = "request",
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """throttle.wait -> fn(); on 429 retry with backoff (FT-2)."""
    last_exc: BaseException | None = None
    for attempt in range(config.yt_max_retries + 1):
        _throttle(config).wait()
        try:
            return fn()
        except Exception as exc:
            if not is_429(exc) or attempt >= config.yt_max_retries:
                raise
            last_exc = exc
            delay = config.yt_backoff_sec * (2 ** attempt) + random.uniform(
                0, config.yt_backoff_sec
            )
            log.info(
                "%s: 429 — retry %d/%d in %.0fs",
                what, attempt + 1, config.yt_max_retries, delay,
            )
            sleep(delay)
    raise last_exc  # unreachable, keeps mypy happy
