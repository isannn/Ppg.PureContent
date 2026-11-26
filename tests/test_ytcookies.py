from __future__ import annotations

import hashlib
from http.cookiejar import Cookie, CookieJar

import pytest

from purecontent.ytcookies import (
    YT_ORIGIN,
    CookiesError,
    browser_spec,
    cookie_opts,
    find_sapisid,
    sapisid_hash,
)


def _config(file: str | None = None, browser: str | None = None):
    from purecontent.config import Config

    return Config(
        pg_conn=None,
        pc_proxy=None,
        media_dir=None,  # type: ignore[arg-type]
        ollama_url="",
        llm_model=None,
        llm_base_url="",
        llm_api_key=None,
        log_level="INFO",
        transcriber_cmd=None,
        transcriber_timeout_sec=0,
        ffmpeg_bin="ffmpeg",
        subscope_conn=None,
        ocr_cmd=None,
        ocr_timeout_sec=0,
        yt_min_interval=0,
        yt_max_retries=0,
        yt_backoff_sec=0,
        yt_retry_after_hours=0,
        subscope_media_dir=None,
        yt_cookies_file=file,
        yt_cookies_from_browser=browser,
    )


def test_config_cookie_fields_default_none() -> None:
    from purecontent.config import Config

    cfg = _config()
    assert cfg.yt_cookies_file is None
    assert cfg.yt_cookies_from_browser is None


# --- browser_spec ------------------------------------------------------------

def test_browser_spec_plain() -> None:
    assert browser_spec("firefox") == ("firefox",)


def test_browser_spec_with_profile() -> None:
    assert browser_spec("chrome:Default") == ("chrome", "Default")


def test_browser_spec_empty_raises() -> None:
    with pytest.raises(CookiesError):
        browser_spec("::")


# --- cookie_opts -------------------------------------------------------------

def test_cookie_opts_empty_when_unconfigured() -> None:
    assert cookie_opts(_config()) == {}


def test_cookie_opts_file_wins() -> None:
    cfg = _config(file="D:/c.txt", browser="firefox")
    assert cookie_opts(cfg) == {"cookiefile": "D:/c.txt"}


def test_cookie_opts_browser() -> None:
    cfg = _config(browser="chrome:Default")
    assert cookie_opts(cfg) == {"cookiesfrombrowser": ("chrome", "Default")}


# --- find_sapisid ------------------------------------------------------------

def _jar(*entries: tuple[str, str, str]) -> CookieJar:
    jar = CookieJar()
    for domain, name, value in entries:
        jar.set_cookie(
            Cookie(
                version=0, name=name, value=value, port=None, port_specified=False,
                domain=domain, domain_specified=True, domain_initial_dot=True,
                path="/", path_specified=True, secure=True, expires=None,
                discard=True, comment=None, comment_url=None, rest={},
            )
        )
    return jar


def test_find_sapisid_prefers_youtube_domain() -> None:
    jar = _jar(
        ("other.com", "SAPISID", "wrong"),
        (".youtube.com", "SAPISID", "right"),
    )
    assert find_sapisid(jar) == "right"


def test_find_sapisid_secure_variant() -> None:
    jar = _jar((".youtube.com", "__Secure-3PAPISID", "sec"))
    assert find_sapisid(jar) == "sec"


def test_find_sapisid_missing() -> None:
    jar = _jar((".youtube.com", "SID", "x"))
    assert find_sapisid(jar) is None


# --- sapisid_hash --------------------------------------------------------------

def test_sapisid_hash_known_vector() -> None:
    expected = hashlib.sha1(f"1700000000 sid {YT_ORIGIN}".encode()).hexdigest()
    assert sapisid_hash("sid", ts=1700000000) == f"SAPISIDHASH 1700000000_{expected}"
