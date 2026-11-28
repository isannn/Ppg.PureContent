"""Browser-TLS media downloader (FR-032).

YouTube throttles googlevideo downloads by client TLS signature:
yt-dlp's OpenSSL fingerprint gets ~25 KB/s after flagging while a
browser holds MB/s on the same exit IP. curl_cffi with Chrome
impersonation passes at full speed — so yt-dlp only resolves the
format URL/headers and the body is fetched here via ranged GETs.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import yt_dlp

log = logging.getLogger(__name__)

CHUNK_BYTES = 8 * 1024 * 1024  # range chunk size
CHUNK_RETRIES = 3
REQ_TIMEOUT = 120


class DownloadError(RuntimeError):
    """Clean media download failure."""


def _pick_http(info: dict, selector: str) -> dict:
    """Pick a directly-downloadable format (http/https URL only).

    yt-dlp selectors may resolve to HLS/DASH manifests (m3u8) that can't
    be range-fetched as one file — so we pick from the raw format list:
    'worst' -> lowest-bitrate video; 'bestaudio' -> highest-bitrate
    audio-only.
    """
    fmts = [
        f
        for f in info.get("formats") or []
        if (f.get("protocol") or "") in ("http", "https")
        and (f.get("url") or "").startswith("http")
    ]
    if not fmts:
        raise DownloadError(f"no direct-http formats for {selector!r}")
    if "audio" in selector:
        cand = [
            f
            for f in fmts
            if f.get("vcodec") in (None, "none")
            and f.get("acodec") not in (None, "none")
        ]
        pick = max(
            cand or fmts, key=lambda f: f.get("abr") or f.get("tbr") or 0
        )
    else:
        cand = [f for f in fmts if f.get("vcodec") not in (None, "none")]
        pick = min(
            cand or fmts,
            key=lambda f: f.get("tbr") or f.get("filesize") or 0,
        )
    return pick


def resolve_format(
    video_url: str, selector: str, proxy: str | None
) -> tuple[str, dict[str, str], str]:
    """yt-dlp metadata -> (cdn_url, http_headers, ext) for the selector."""
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "skip_download": True,
    }
    if proxy:
        opts["proxy"] = proxy
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(video_url, download=False)
    except Exception as exc:
        raise DownloadError(f"format resolve failed: {exc}") from exc
    fmt = _pick_http(info, selector)
    return (
        fmt["url"],
        fmt.get("http_headers") or {},
        fmt.get("ext") or "mp4",
    )


def _req_range(
    cdn_url: str, headers: dict, start: int, end: int, proxies
):
    from curl_cffi import requests as creq

    hdrs = dict(headers)
    hdrs["Range"] = f"bytes={start}-{end}"
    return creq.get(
        cdn_url,
        headers=hdrs,
        impersonate="chrome131",
        proxies=proxies,
        timeout=REQ_TIMEOUT,
    )


def _get_chunk(cdn_url, headers, pos, end, proxies) -> bytes:
    last: Exception | None = None
    for _ in range(CHUNK_RETRIES):
        try:
            r = _req_range(cdn_url, headers, pos, end, proxies)
            r.raise_for_status()
            return r.content
        except Exception as exc:  # network + http
            last = exc
            time.sleep(1.5)
    raise DownloadError(f"chunk @{pos} failed: {last}")


def _proxies(proxy: str | None):
    """curl_cffi proxies dict; socks5 -> socks5h for remote DNS (manifest.
    googlevideo.com doesn't resolve locally, only via the proxy)."""
    if not proxy:
        return None
    p = "socks5h://" + proxy.split("://", 1)[1] if proxy.startswith(
        "socks5://"
    ) else proxy
    return {"http": p, "https": p}


def download_url(
    cdn_url: str, headers: dict, dest: Path, proxy: str | None
) -> Path:
    """Download cdn_url to dest via ranged GETs (browser TLS, resumable)."""
    proxies = _proxies(proxy)
    total: int | None = None
    try:
        r = _req_range(cdn_url, headers, 0, 0, proxies)
        cr = r.headers.get("Content-Range", "")
        if "/" in cr:
            total = int(cr.rsplit("/", 1)[-1])
    except Exception:
        pass
    tmp = dest.parent / (dest.name + ".part")
    pos = 0
    t0 = time.time()
    with open(tmp, "wb") as fh:
        while total is None or pos < total:
            end = pos + CHUNK_BYTES - 1
            if total is not None:
                end = min(end, total - 1)
            expected = end - pos + 1
            body = _get_chunk(cdn_url, headers, pos, end, proxies)
            if not body:
                break
            fh.write(body)
            pos += len(body)
            if len(body) < expected:
                break
    if total is not None and pos < total:
        raise DownloadError(f"short download: {pos}/{total} bytes")
    tmp.replace(dest)
    dt = max(time.time() - t0, 0.1)
    log.info(
        "downloaded %s: %.1f MB in %.0fs (%.0f KB/s)",
        dest.name, pos / 1e6, dt, pos / dt / 1024,
    )
    return dest
