from __future__ import annotations

from pathlib import Path

import pytest

import purecontent
from purecontent.cli import build_parser, main
from purecontent.config import Config, load_config


def test_package_version() -> None:
    assert purecontent.__version__


def test_parser_lists_commands() -> None:
    help_text = build_parser().format_help()
    assert "init-db" in help_text
    assert "status" in help_text


def test_unknown_command_exits_nonzero() -> None:
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["bogus"])
    assert exc.value.code != 0


def test_load_config_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("PG_CONN", "PC_PROXY", "MEDIA_DIR", "OLLAMA_URL", "LLM_MODEL", "LOG_LEVEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("purecontent.config.load_dotenv", lambda **_: None)
    config = load_config()
    assert config.pg_conn is None
    assert config.log_level == "INFO"
    assert config.media_dir == Path("media")


def test_status_without_pg_conn_returns_1(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "purecontent.cli.load_config",
        lambda: Config(
            pg_conn=None,
            pc_proxy=None,
            media_dir=Path("media"),
            ollama_url="http://localhost:11434",
            llm_model=None,
            llm_base_url="http://localhost:11434/v1",
            llm_api_key=None,
            log_level="WARNING",
            transcriber_cmd=None,
            transcriber_timeout_sec=3600,
            ffmpeg_bin="ffmpeg",
            subscope_conn=None,
            ocr_cmd=None,
            ocr_timeout_sec=120,
            yt_min_interval=0.0,
            yt_max_retries=3,
            yt_backoff_sec=30.0,
            yt_retry_after_hours=1.0,
            subscope_media_dir=None,
        ),
    )
    assert main(["status"]) == 1
    assert "PG_CONN" in capsys.readouterr().err
