from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    pg_conn: str | None       # catalog DSN; None = commands needing DB will fail cleanly
    pc_proxy: str | None      # socks5 proxy for YouTube ingest; None = direct
    media_dir: Path           # root for media artifacts (frames etc.)
    ollama_url: str
    llm_model: str | None
    llm_base_url: str             # OpenAI-compatible endpoint (Ollama /v1 or external)
    llm_api_key: str | None       # bearer token; None = local unauthenticated
    log_level: str
    transcriber_cmd: str | None       # external transcriber cmd template ({audio}/{out})
    transcriber_timeout_sec: int      # subprocess timeout for the transcriber
    ffmpeg_bin: str                   # ffmpeg executable (PATH or absolute)
    subscope_conn: str | None         # read-only DSN for db_subscope (FR-008)
    ocr_cmd: str | None               # external OCR cmd template {image}/{out} (FR-013)
    ocr_timeout_sec: int              # per-page OCR timeout (FR-013)
    yt_min_interval: float            # min seconds between YT requests (FR-015)
    yt_max_retries: int               # 429 retries per request (FR-015)
    yt_backoff_sec: float             # base backoff seconds (FR-015)
    yt_retry_after_hours: float       # auto-retry failed after N hours (FR-015)
    subscope_media_dir: str | None    # SubScope media store root (FR-018)
    yt_cookies_file: str | None = None       # Netscape cookies.txt, private YT (FR-028)
    yt_cookies_from_browser: str | None = None  # yt-dlp spec "browser[:profile]"


def load_config() -> Config:
    load_dotenv(override=True)  # project .env wins over inherited env
    return Config(
        pg_conn=os.environ.get("PG_CONN") or None,
        pc_proxy=os.environ.get("PC_PROXY") or None,
        media_dir=Path(os.environ.get("MEDIA_DIR", "media")),
        ollama_url=os.environ.get("OLLAMA_URL", "http://localhost:11434"),
        llm_model=os.environ.get("LLM_MODEL") or None,
        llm_base_url=os.environ.get(
            "LLM_BASE_URL", "http://localhost:11434/v1"
        ),
        llm_api_key=os.environ.get("LLM_API_KEY") or None,
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        transcriber_cmd=os.environ.get("PC_TRANSCRIBER_CMD") or None,
        transcriber_timeout_sec=int(
            os.environ.get("PC_TRANSCRIBER_TIMEOUT", "3600")
        ),
        ffmpeg_bin=os.environ.get("FFMPEG_BIN", "ffmpeg"),
        subscope_conn=os.environ.get("SUBSCOPE_CONN") or None,
        ocr_cmd=os.environ.get("OCR_CMD") or None,
        ocr_timeout_sec=int(os.environ.get("OCR_TIMEOUT_SEC", "120")),
        yt_min_interval=float(os.environ.get("PC_YT_MIN_INTERVAL", "2")),
        yt_max_retries=int(os.environ.get("PC_YT_MAX_RETRIES", "3")),
        yt_backoff_sec=float(os.environ.get("PC_YT_BACKOFF_SEC", "30")),
        yt_retry_after_hours=float(os.environ.get("PC_YT_RETRY_AFTER_SEC", "3600")) / 3600,
        subscope_media_dir=os.environ.get("SUBSCOPE_MEDIA_DIR") or None,
        yt_cookies_file=os.environ.get("PC_YT_COOKIES_FILE") or None,
        yt_cookies_from_browser=(
            os.environ.get("PC_YT_COOKIES_FROM_BROWSER") or None
        ),
    )
