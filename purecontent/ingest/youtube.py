"""YouTube source resolution via yt-dlp flat-playlist (metadata only, no media).

FR-002: `sources add` resolves a video / playlist / channel URL into a
canonical source ref plus a list of catalog items. Shorts are excluded.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import yt_dlp

log = logging.getLogger(__name__)

SHORTS_MAX_SEC = 60          # entries at or below this duration are treated as shorts
PROGRESS_EVERY = 200         # log resolve progress every N entries
SOCKET_TIMEOUT_SEC = 30
INSERT_BATCH = 500           # also used by db.insert_items

_YT_HOST_RE = re.compile(r"(?:^|\.)youtube(?:-nocookie)?\.com$|^youtu\.be$", re.I)
_SHORTS_RE = re.compile(r"/shorts/", re.I)
_CHANNEL_PATH_RE = re.compile(r"/(?:@[^/]+|channel/[^/]+|c/[^/]+|user/[^/]+)", re.I)
_CHANNEL_TABS = (
    "featured", "videos", "shorts", "streams", "podcasts",
    "releases", "playlists", "courses", "membership", "store",
)


class ResolveError(RuntimeError):
    """Clean user-facing resolve failure (mapped to exit code 1 by the CLI)."""


@dataclass(frozen=True)
class ResolvedItem:
    ext_id: str
    title: str | None
    author: str | None
    duration_sec: int | None
    published_at: datetime | None
    lang: str | None
    meta: dict[str, Any]


@dataclass(frozen=True)
class ResolvedSource:
    kind: str                       # yt_video | yt_playlist | yt_channel
    ref: str                        # canonical source URL
    title: str | None
    meta: dict[str, Any]
    items: list[ResolvedItem]
    skipped_shorts: int


def classify_url(url: str) -> str:
    """Return the source kind for a YouTube URL. Raises ResolveError."""
    if _SHORTS_RE.search(url):
        raise ResolveError("shorts URLs are not supported")
    host = re.sub(r"^https?://", "", url, flags=re.I).split("/", 1)[0].split(":", 1)[0]
    if not _YT_HOST_RE.search(host):
        raise ResolveError(f"not a YouTube URL: {url}")
    if "list=" in url:
        return "yt_playlist"
    if _CHANNEL_PATH_RE.search(url):
        return "yt_channel"
    if "watch?v=" in url or re.fullmatch(r"youtu\.be", host, re.I) or "/watch" in url:
        return "yt_video"
    raise ResolveError(f"cannot classify YouTube URL (video/playlist/channel expected): {url}")


def is_short(entry: dict[str, Any]) -> bool:
    """True when the flat-playlist entry is a short (URL and/or duration)."""
    url = str(entry.get("webpage_url") or entry.get("url") or "")
    if _SHORTS_RE.search(url):
        return True
    duration = entry.get("duration")
    return duration is not None and duration <= SHORTS_MAX_SEC


def filter_new(
    items: list[ResolvedItem], existing_ids: set[str]
) -> list[ResolvedItem]:
    """Items whose ext_id is not already in the catalog; deduped, order kept."""
    seen = set(existing_ids)
    return [it for it in items if it.ext_id not in seen and not seen.add(it.ext_id)]


def map_entry(entry: dict[str, Any], playlist_id: str | None = None) -> ResolvedItem:
    """Map a yt-dlp (flat) entry dict onto a catalog item payload."""
    return ResolvedItem(
        ext_id=str(entry.get("id") or entry.get("url") or ""),
        title=entry.get("title"),
        author=entry.get("channel") or entry.get("uploader"),
        duration_sec=_as_int(entry.get("duration")),
        published_at=_published_at(entry),
        lang=entry.get("language"),
        meta={
            "webpage_url": entry.get("webpage_url") or entry.get("url"),
            "channel_id": entry.get("channel_id"),
            "playlist_id": playlist_id,
        },
    )


def resolve_source(
    url: str,
    proxy: str | None = None,
    cookies: dict[str, Any] | None = None,
) -> ResolvedSource:
    """Resolve a YouTube URL into a canonical source + items. Raises ResolveError."""
    kind = classify_url(url)
    extract_url = _channel_videos_url(url) if kind == "yt_channel" else url
    log.info("resolving %s as %s via %s", url, kind, extract_url)
    info = _extract(extract_url, proxy, cookies)
    entries = _video_entries(info, kind)
    playlist_id = str(info.get("id")) if kind == "yt_playlist" else None

    items: list[ResolvedItem] = []
    skipped = 0
    for n, entry in enumerate(entries, 1):
        if n % PROGRESS_EVERY == 0:
            log.info("resolve progress: %d entries mapped", n)
        if is_short(entry):
            skipped += 1
            continue
        if not (entry.get("id") or entry.get("url")):
            continue
        items.append(map_entry(entry, playlist_id))
    if skipped:
        log.info("skipped %d shorts", skipped)

    return ResolvedSource(
        kind=kind,
        ref=_canonical_ref(info, kind, url),
        title=info.get("title") or info.get("uploader") or info.get("channel"),
        meta={
            "uploader_id": info.get("uploader_id"),
            "channel_id": info.get("channel_id"),
            "original_url": url,
        },
        items=items,
        skipped_shorts=skipped,
    )


def _extract(
    url: str, proxy: str | None, cookies: dict[str, Any] | None = None
) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "extract_flat": "in_playlist",
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": SOCKET_TIMEOUT_SEC,
    }
    if proxy:
        opts["proxy"] = proxy
    if cookies:
        opts.update(cookies)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        raise ResolveError(_clean_ytdlp_error(exc)) from exc
    except Exception as exc:  # network libs raise their own hierarchies
        raise ResolveError(f"resolve failed: {exc}") from exc
    if not isinstance(info, dict):
        raise ResolveError("yt-dlp returned no metadata")
    return info


def _video_entries(info: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    """Return the flat video entries for the resolved info dict."""
    if kind == "yt_video":
        return [info] if not info.get("entries") else list(info["entries"])
    entries = list(info.get("entries") or [])
    # channel tab object: entries are sub-playlists, pick the 'videos' tab
    for entry in entries:
        if str(entry.get("id")) == "videos" and entry.get("entries") is not None:
            return list(entry["entries"])
    return entries


def _canonical_ref(info: dict[str, Any], kind: str, original_url: str) -> str:
    if kind == "yt_video":
        return f"https://www.youtube.com/watch?v={info.get('id')}"
    if kind == "yt_playlist":
        return f"https://www.youtube.com/playlist?list={info.get('id')}"
    return (
        info.get("channel_url")
        or info.get("uploader_url")
        or _channel_videos_url(original_url)
    )


def _channel_videos_url(url: str) -> str:
    """Normalize a channel URL to its /videos tab (avoids pulling shorts tab)."""
    base = url.split("?", 1)[0].rstrip("/")
    tail = base.rsplit("/", 1)[-1]
    if tail in _CHANNEL_TABS:
        base = base.rsplit("/", 1)[0]
    return f"{base}/videos"


def _published_at(entry: dict[str, Any]) -> datetime | None:
    ts = entry.get("timestamp") or entry.get("release_timestamp")
    if ts:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc)
    upload_date = entry.get("upload_date")  # YYYYMMDD
    if upload_date and re.fullmatch(r"\d{8}", str(upload_date)):
        return datetime.strptime(str(upload_date), "%Y%m%d").replace(tzinfo=timezone.utc)
    return None


def _as_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _clean_ytdlp_error(exc: yt_dlp.utils.DownloadError) -> str:
    msg = str(exc).splitlines()[-1] if str(exc) else "unknown yt-dlp error"
    return re.sub(r"\s+", " ", msg).strip()
