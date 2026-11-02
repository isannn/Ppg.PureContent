from __future__ import annotations

from pathlib import Path

import pytest

from purecontent.pipeline import (
    LockBusy,
    PipelineFailed,
    RunLock,
    STAGES,
    run_pipeline,
    select_stages,
)


def test_select_stages_all() -> None:
    assert select_stages() == list(STAGES)


def test_select_stages_only() -> None:
    assert select_stages(only="transcripts,summarize") == [
        "transcripts", "summarize"
    ]


def test_select_stages_skip() -> None:
    assert "summarize" not in select_stages(skip="summarize")
    assert "sync" in select_stages(skip="summarize")


def test_select_stages_unknown() -> None:
    with pytest.raises(ValueError, match="unknown stages"):
        select_stages(only="bogus")
    with pytest.raises(ValueError, match="unknown stages"):
        select_stages(skip="bogus")


def test_run_lock(tmp_path: Path) -> None:
    with RunLock(tmp_path):
        assert (tmp_path / ".run.lock").exists()
        with pytest.raises(LockBusy):
            with RunLock(tmp_path):
                pass
    assert not (tmp_path / ".run.lock").exists()


def test_run_lock_force(tmp_path: Path) -> None:
    (tmp_path / ".run.lock").write_text("stale")
    with RunLock(tmp_path, force=True):
        pass  # acquired despite stale file
    assert not (tmp_path / ".run.lock").exists()


class _Cfg:
    def __init__(self, media_dir):
        self.media_dir = media_dir
        self.subscope_conn = None


def test_run_pipeline_dry(tmp_path: Path, capsys) -> None:
    outcomes = run_pipeline(None, _Cfg(tmp_path), only="sync", dry=True)
    assert outcomes == {"sync": "dry"}
    assert "sync" in capsys.readouterr().out


def test_run_pipeline_stage_failure(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setitem(STAGES, "sync", lambda *a: "ok-stage")
    monkeypatch.setitem(
        STAGES, "scan", lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    with pytest.raises(PipelineFailed, match="scan=error:boom"):
        run_pipeline(None, _Cfg(tmp_path), only="sync,scan")
