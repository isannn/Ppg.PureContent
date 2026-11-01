from __future__ import annotations

import pytest

from purecontent.ops import _item_error, run_retry


def test_item_error_keys() -> None:
    assert _item_error({"transcript": {"error": "HTTP 429"}}) == (
        "transcript", "HTTP 429"
    )
    assert _item_error({"frames": {"error": "ffmpeg boom"}}) == (
        "frames", "ffmpeg boom"
    )
    assert _item_error({"extract": {"format": ".pdf"}}) == (None, None)
    assert _item_error({}) == (None, None)


def test_item_error_long_truncated() -> None:
    stage, err = _item_error({"summary": {"error": "x" * 200}})
    assert stage == "summary" and len(err) == 80


class _Conn:
    """Capture retry_items calls via db monkeypatch — see test below."""


def test_run_retry_bad_stage() -> None:
    with pytest.raises(ValueError, match="unknown stage"):
        run_retry(None, stage="bogus")


def test_parser_retry_runs() -> None:
    from purecontent.cli import build_parser

    p = build_parser()
    a = p.parse_args(["retry", "--kind", "video", "--dry"])
    assert a.command == "retry" and a.kind == "video" and a.dry
    a = p.parse_args(["retry", "--source", "3", "--item", "9", "--stage", "frames"])
    assert a.source_id == 3 and a.item_id == 9 and a.stage == "frames"
    a = p.parse_args(["runs", "list", "--kind", "extract", "--limit", "5"])
    assert a.command == "runs" and a.runs_cmd == "list" and a.limit == 5
    a = p.parse_args(["runs", "cleanup", "--hours", "4"])
    assert a.runs_cmd == "cleanup" and a.hours == 4
