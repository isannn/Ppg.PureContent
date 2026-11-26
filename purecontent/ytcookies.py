"""YouTube cookie/auth helpers (FR-028).

Private playlists (Watch Later) need an authenticated yt-dlp session.
Cookies come from env config: a Netscape cookies.txt file preferred,
or yt-dlp's cookiesfrombrowser spec. The same jar feeds the Innertube
SAPISIDHASH authorization used by the drain stage — one cookie source
for both read and write paths.
"""

from __future__ import annotations

import hashlib
import time
from http.cookiejar import CookieJar
from typing import Any

YT_ORIGIN = "https://www.youtube.com"
_SAPISID_NAMES = ("SAPISID", "__Secure-3PAPISID")
_YT_COOKIE_DOMAIN = "youtube.com"


class CookiesError(RuntimeError):
    """Clean user-facing cookie configuration failure."""


def browser_spec(value: str) -> tuple:
    """Parse 'browser[:profile]' into the yt-dlp cookiesfrombrowser tuple."""
    parts = [p for p in value.split(":") if p]
    if not parts:
        raise CookiesError(f"empty browser spec: {value!r}")
    return tuple(parts)


def cookie_opts(config) -> dict[str, Any]:
    """yt-dlp options dict for cookies; {} when not configured (public only).

    File wins over browser: an explicit cookies.txt is reproducible and
    does not depend on the browser being closed/unlocked.
    """
    if config.yt_cookies_file:
        return {"cookiefile": config.yt_cookies_file}
    if config.yt_cookies_from_browser:
        return {
            "cookiesfrombrowser": browser_spec(config.yt_cookies_from_browser)
        }
    return {}


def load_cookiejar(config) -> CookieJar:
    """Load the configured cookies into a jar (raises CookiesError)."""
    import yt_dlp
    from yt_dlp.cookies import load_cookies as _load

    opts = cookie_opts(config)
    if not opts:
        raise CookiesError(
            "no YouTube cookies configured — set PC_YT_COOKIES_FILE "
            "or PC_YT_COOKIES_FROM_BROWSER in .env"
        )
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
        try:
            return _load(
                opts.get("cookiefile"), opts.get("cookiesfrombrowser"), ydl
            )
        except Exception as exc:
            raise CookiesError(f"cookie load failed: {exc}") from exc


def find_sapisid(jar: CookieJar) -> str | None:
    """SAPISID/__Secure-3PAPISID value for youtube.com from the jar."""
    for cookie in jar:
        domain = (cookie.domain or "").lstrip(".")
        if domain.endswith(_YT_COOKIE_DOMAIN) and cookie.name in _SAPISID_NAMES:
            return cookie.value
    return None


def sapisid_hash(sapisid: str, origin: str = YT_ORIGIN, ts: int | None = None) -> str:
    """Authorization header value: 'SAPISIDHASH <ts>_<sha1(ts sid origin)>'."""
    ts = int(time.time()) if ts is None else ts
    digest = hashlib.sha1(f"{ts} {sapisid} {origin}".encode()).hexdigest()
    return f"SAPISIDHASH {ts}_{digest}"
