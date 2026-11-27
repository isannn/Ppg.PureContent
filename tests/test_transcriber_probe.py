"""FR-029: lang-ID probe — header parsing, cmd selection, probe wiring."""

from __future__ import annotations

from pathlib import Path

import pytest

from purecontent.config import Config, _parse_cmds_json
from purecontent.extract.transcripts import (
    ExtractError,
    parse_probe_language,
    select_transcriber_cmd,
)


def _config(**kw) -> Config:
    base = dict(
        pg_conn=None,
        pc_proxy=None,
        media_dir=Path("media"),
        ollama_url="",
        llm_model=None,
        llm_base_url="",
        llm_api_key=None,
        log_level="INFO",
        transcriber_cmd="default-cmd",
        transcriber_timeout_sec=10,
        ffmpeg_bin="ffmpeg",
        subscope_conn=None,
        ocr_cmd=None,
        ocr_timeout_sec=120,
        yt_min_interval=0.0,
        yt_max_retries=3,
        yt_backoff_sec=30.0,
        yt_retry_after_hours=1.0,
        subscope_media_dir=None,
    )
    base.update(kw)
    return Config(**base)


# --- header parsing (AC-1) ---------------------------------------------------


def test_parse_probe_language() -> None:
    header = (
        "source: sample.wav\n"
        "model: base (cuda/float32) | language: en (97%) | "
        "duration: 00:01:30 | diarization: off\n"
    )
    assert parse_probe_language(header) == ("en", 0.97)


def test_parse_probe_language_na() -> None:
    header = "model: gigaam-v3-e2e-rnnt (cuda/fp32) | language: ru (n/a) | x\n"
    assert parse_probe_language(header) == ("ru", None)


def test_parse_probe_language_missing() -> None:
    assert parse_probe_language("no language info here") == (None, None)


# --- cmds JSON parsing -------------------------------------------------------


def test_parse_cmds_json() -> None:
    assert _parse_cmds_json(None) == {}
    assert _parse_cmds_json('{"en": "cmd-en", "*": "cmd-x"}') == {
        "en": "cmd-en",
        "*": "cmd-x",
    }


def test_parse_cmds_json_bad() -> None:
    with pytest.raises(ValueError, match="PC_TRANSCRIBER_CMDS"):
        _parse_cmds_json("{not json")
    with pytest.raises(ValueError, match="PC_TRANSCRIBER_CMDS"):
        _parse_cmds_json('["en"]')


# --- cmd selection (AC-2) ----------------------------------------------------


def _probe_config() -> Config:
    return _config(
        transcriber_cmds={
            "en": "cmd-en",
            "ru": "cmd-ru",
            "*": "cmd-fallback",
        }
    )


def test_select_mapped_lang() -> None:
    assert select_transcriber_cmd("en", 0.97, _probe_config()) == "cmd-en"


def test_select_unmapped_lang_uses_star() -> None:
    assert select_transcriber_cmd("de", 0.9, _probe_config()) == "cmd-fallback"


def test_select_low_prob_uses_star() -> None:
    assert select_transcriber_cmd("en", 0.4, _probe_config()) == "cmd-fallback"


def test_select_unknown_prob_uses_star() -> None:
    assert select_transcriber_cmd("ru", None, _probe_config()) == "cmd-fallback"


def test_select_no_star_falls_back_to_default() -> None:
    cfg = _config(transcriber_cmds={"en": "cmd-en"})
    assert select_transcriber_cmd("de", 0.9, cfg) == "default-cmd"


def test_select_nothing_configured() -> None:
    cfg = _config(transcriber_cmd=None)
    with pytest.raises(ExtractError, match="not configured"):
        select_transcriber_cmd("en", 0.9, cfg)


# --- probe wiring in _transcriber_path (AC-3) --------------------------------


def _stub_fallback(monkeypatch, tmp_path, probe_txt: str | None, probe_raises=None):
    """Stub download_audio/run_transcriber; returns captured full cmd."""
    from purecontent.extract import transcripts as tr

    audio = tmp_path / "items" / "1" / "audio.m4a"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"fake")
    monkeypatch.setattr(tr, "download_audio", lambda *a, **k: audio)
    monkeypatch.setattr(tr, "_cut_sample", lambda *a, **k: tmp_path / "sample.wav")

    calls: list[str] = []

    def fake_run(cmd, path, out_dir, timeout):
        calls.append(cmd)
        out_dir.mkdir(parents=True, exist_ok=True)
        txt = out_dir / "out.txt"
        if cmd == "probe-cmd":
            if probe_raises:
                raise probe_raises
            txt.write_text(
                f"model: base (cuda/f32) | language: {probe_txt} | x\n"
            )
        else:
            txt.write_text("[00:00:01 --> 00:00:02] hello\n")
        return txt

    monkeypatch.setattr(tr, "run_transcriber", fake_run)
    return calls


def test_probe_selects_lang_cmd(monkeypatch, tmp_path) -> None:
    from purecontent.extract.transcripts import _transcriber_path

    calls = _stub_fallback(monkeypatch, tmp_path, "en (97%)")
    cfg = _config(
        media_dir=tmp_path,
        transcribe_probe_cmd="probe-cmd",
        transcriber_cmds={"en": "cmd-en", "*": "cmd-fallback"},
    )
    cues, origin, lang, prob = _transcriber_path(
        {"id": 1, "ext_id": "x", "meta": {}}, cfg
    )
    assert calls == ["probe-cmd", "cmd-en"]
    assert (lang, prob) == ("en", 0.97)
    assert origin == "whisper" and len(cues) == 1


def test_probe_failure_uses_default(monkeypatch, tmp_path) -> None:
    from purecontent.extract.transcripts import _transcriber_path

    calls = _stub_fallback(
        monkeypatch, tmp_path, None, probe_raises=ExtractError("probe boom")
    )
    cfg = _config(
        media_dir=tmp_path,
        transcribe_probe_cmd="probe-cmd",
        transcriber_cmds={"en": "cmd-en", "*": "cmd-fallback"},
    )
    _transcriber_path({"id": 1, "ext_id": "x", "meta": {}}, cfg)
    assert calls == ["probe-cmd", "cmd-fallback"]


def test_no_probe_uses_transcriber_cmd(monkeypatch, tmp_path) -> None:
    from purecontent.extract.transcripts import _transcriber_path

    calls = _stub_fallback(monkeypatch, tmp_path, None)
    cfg = _config(media_dir=tmp_path)
    _transcriber_path({"id": 1, "ext_id": "x", "meta": {}}, cfg)
    assert calls == ["default-cmd"]
