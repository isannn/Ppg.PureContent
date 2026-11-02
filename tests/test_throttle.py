from __future__ import annotations

import urllib.error
from unittest.mock import MagicMock

import pytest

from purecontent.extract.throttle import (
    Throttle,
    backoff_delays,
    call_with_retry,
    is_429,
)


class _Cfg:
    yt_min_interval = 0.0
    yt_max_retries = 2
    yt_backoff_sec = 30.0


def _http429():
    return urllib.error.HTTPError("u", 429, "Too Many", None, None)


def test_is_429() -> None:
    assert is_429(_http429())
    wrapped = RuntimeError("wrapper")
    wrapped.__cause__ = _http429()
    assert is_429(wrapped)
    assert is_429(Exception("HTTP Error 429: Too Many Requests"))
    assert not is_429(Exception("other"))


def test_backoff_delays_growth() -> None:
    delays = list(backoff_delays(3, 30.0))
    assert len(delays) == 3
    assert all(30 * 2**i <= d <= 30 * 2**i + 30 for i, d in enumerate(delays))


def test_call_with_retry_recovers() -> None:
    calls = {"n": 0}
    sleeps = []

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise _http429()
        return "ok"

    assert call_with_retry(flaky, _Cfg(), "test", sleep=sleeps.append) == "ok"
    assert calls["n"] == 3 and len(sleeps) == 2


def test_call_with_retry_exhausts() -> None:
    def always():
        raise _http429()

    with pytest.raises(urllib.error.HTTPError):
        call_with_retry(always, _Cfg(), "test", sleep=lambda s: None)


def test_call_with_retry_non_429_passthrough() -> None:
    def boom():
        raise ValueError("not 429")

    with pytest.raises(ValueError):
        call_with_retry(boom, _Cfg(), "test", sleep=lambda s: None)


def test_throttle_interval() -> None:
    t = Throttle(1.0)
    t.wait()
    import time

    t0 = time.monotonic()
    t.wait()
    assert time.monotonic() - t0 >= 0.9
