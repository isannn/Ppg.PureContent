"""YouTube subtitle tracks: pick, fetch and parse into timed cues (FR-003).

Primary extract path — subtitle files via yt-dlp without downloading
media. Track choice: manual ru -> manual en -> auto ru -> auto en (FT-2).
Auto captions carry rolling duplicates cleaned by ``dedup_auto`` (FT-4).
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from html import unescape
from typing import Any

import yt_dlp

from .chunker import Cue

log = logging.getLogger(__name__)

LANG_PRIORITY = ("ru", "en")          # FT-2 language preference order
TRACK_FORMAT_PRIORITY = ("vtt", "srv3", "json3")
SOCKET_TIMEOUT_SEC = 30

_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_INLINE_TS_RE = re.compile(r"<\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}>")
_TS_RE = re.compile(
    r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})"
)
_CUE_LINE_RE = re.compile(r"^(?P<start>[^\s]+)\s+-->\s+(?P<end>[^\s]+)(?P<rest>.*)$")


class SubtitleError(RuntimeError):
    """Clean user-facing subtitle fetch/parse failure."""


@dataclass(frozen=True)
class Track:
    """Chosen subtitle track (FT-2)."""

    origin: str  # manual | auto | supadata
    lang: str
    url: str
    ext: str
    via: str | None = None  # "subproxy" when fetched via CF worker (FR-031)


def _lang_match(key: str, lang: str) -> bool:
    """'ru' matches 'ru', 'ru-RU', 'ru-x-…'; skips service tracks."""
    lowered = key.lower()
    if "live_chat" in lowered or lowered.endswith("-orig"):
        return False
    return lowered == lang or lowered.startswith(lang + "-")


def pick_track(info: dict[str, Any]) -> Track | None:
    """Pick the best subtitle track from a yt-dlp info dict (pure function).

    Order: manual ru -> manual en -> auto ru -> auto en. Within a track,
    vtt preferred over srv3 over json3.
    """
    sources = (
        ("manual", info.get("subtitles") or {}),
        ("auto", info.get("automatic_captions") or {}),
    )
    for origin, tracks in sources:
        for lang in LANG_PRIORITY:
            for key, formats in tracks.items():
                if not _lang_match(key, lang) or not formats:
                    continue
                for ext in TRACK_FORMAT_PRIORITY:
                    fmt = next((f for f in formats if f.get("ext") == ext), None)
                    if fmt and fmt.get("url"):
                        return Track(origin=origin, lang=key, url=fmt["url"], ext=ext)
    return None


def _ts_ms(ts: str) -> int:
    match = _TS_RE.fullmatch(ts.strip())
    if not match:
        raise SubtitleError(f"bad timestamp: {ts!r}")
    hours, minutes, seconds, millis = (int(g or 0) for g in match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def _clean_text(raw: str) -> str:
    return unescape(_TAG_RE.sub("", _INLINE_TS_RE.sub("", raw))).strip()


def parse_vtt(text: str) -> list[Cue]:
    """Parse a WebVTT payload into cues."""
    cues: list[Cue] = []
    start = end = None
    lines: list[str] = []
    for line in text.splitlines():
        line = line.strip("\ufeff").rstrip()
        cue_line = _CUE_LINE_RE.match(line)
        if cue_line:
            if lines and start is not None:
                cues.append(Cue(start, end, _clean_text(" ".join(lines))))
            start = _ts_ms(cue_line.group("start"))
            end = _ts_ms(cue_line.group("end"))
            lines = []
        elif not line:
            if lines and start is not None:
                cues.append(Cue(start, end, _clean_text(" ".join(lines))))
            start = end = None
            lines = []
        elif start is not None:
            lines.append(line)
    if lines and start is not None:
        cues.append(Cue(start, end, _clean_text(" ".join(lines))))
    return [c for c in cues if c.text]


def parse_json3(text: str) -> list[Cue]:
    """Parse YouTube json3 subtitle payload into cues."""
    data = json.loads(text)
    cues: list[Cue] = []
    for event in data.get("events", []):
        start = event.get("tStartMs")
        segs = event.get("segs") or []
        body = "".join(s.get("utf8", "") for s in segs)
        body = _clean_text(body.replace("\n", " "))
        if start is None or not body:
            continue
        cues.append(Cue(int(start), int(start) + int(event.get("dDurationMs") or 0), body))
    return cues


def parse_srv3(text: str) -> list[Cue]:
    """Parse YouTube srv3 (xml) subtitle payload into cues."""
    root = ET.fromstring(text)
    cues: list[Cue] = []
    for node in root.iter("text"):
        body = _clean_text("".join(node.itertext()))
        start = node.get("start")
        if not body or start is None:
            continue
        start_ms = int(float(start) * 1000)
        end_ms = start_ms + int(float(node.get("dur") or 0) * 1000)
        cues.append(Cue(start_ms, end_ms, body))
    return cues


def parse_track_payload(text: str, ext: str) -> list[Cue]:
    """Dispatch subtitle payload parsing by format."""
    if ext == "vtt":
        return parse_vtt(text)
    if ext == "json3":
        return parse_json3(text)
    if ext == "srv3":
        return parse_srv3(text)
    raise SubtitleError(f"unsupported subtitle format: {ext}")


def _overlap(prev: list[str], cur: list[str]) -> int:
    """Longest suffix-of-prev == prefix-of-cur word overlap (auto-sub dedup)."""
    max_k = min(len(prev), len(cur))
    for k in range(max_k, 0, -1):
        if prev[-k:] == cur[:k]:
            return k
    return 0


def dedup_auto(cues: list[Cue]) -> list[Cue]:
    """Collapse YouTube rolling auto-captions: each cue repeats the tail of
    the previous one plus new words — keep only the new tail (FT-4)."""
    out: list[Cue] = []
    prev_words: list[str] = []
    for cue in cues:
        words = cue.text.split()
        if not words:
            continue
        new_words = words[_overlap(prev_words, words):]
        if new_words:
            out.append(Cue(cue.start_ms, cue.end_ms, " ".join(new_words)))
        prev_words = words
    return out


def _ydl_opts(
    proxy: str | None,
    extra: dict[str, Any] | None = None,
    cookies: dict[str, Any] | None = None,
) -> dict[str, Any]:
    opts: dict[str, Any] = {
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
    if extra:
        opts.update(extra)
    return opts


def get_video_info(
    video_url: str, proxy: str | None, cookies: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Extract full (non-flat) metadata for one video. Raises SubtitleError."""
    try:
        with yt_dlp.YoutubeDL(_ydl_opts(proxy, cookies=cookies)) as ydl:
            info = ydl.extract_info(video_url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        msg = str(exc).splitlines()[-1] if str(exc) else "yt-dlp error"
        raise SubtitleError(re.sub(r"\s+", " ", msg)) from exc
    except Exception as exc:
        raise SubtitleError(f"metadata fetch failed: {exc}") from exc
    if not isinstance(info, dict):
        raise SubtitleError("yt-dlp returned no metadata")
    return info


def fetch_track_text(track: Track, proxy: str | None, config) -> str:
    """Download a subtitle track body through yt-dlp's proxy-aware opener."""
    try:
        with yt_dlp.YoutubeDL(_ydl_opts(proxy)) as ydl:
            if config is not None:
                from .throttle import call_with_retry

                resp_ctx = call_with_retry(
                    lambda: ydl.urlopen(track.url), config, "subtitle download"
                )
            else:
                resp_ctx = ydl.urlopen(track.url)
            with resp_ctx as resp:
                return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        raise SubtitleError(f"subtitle download failed: {exc}") from exc


def fetch_supadata(
    video_url: str, key: str, api_url: str
) -> tuple[list[Cue], Track] | None:
    """Fetch a native transcript via the Supadata API (FR-030).

    Direct connection (api.supadata.ai is not behind the YouTube CDN);
    one call = one credit. Returns (cues, track) with origin='supadata',
    or None on empty/miss/error responses.
    """
    url = (
        f"{api_url}?url={urllib.parse.quote(video_url, safe='')}&mode=native"
    )
    try:
        req = urllib.request.Request(url, headers={"x-api-key": key})
        with urllib.request.urlopen(req, timeout=SOCKET_TIMEOUT_SEC) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        log.warning("supadata fetch failed for %s: %s", video_url, exc)
        return None
    segments = data.get("content") if isinstance(data, dict) else None
    if not segments:
        return None
    cues = [
        Cue(int(s.get("offset") or 0),
            int(s.get("offset") or 0) + int(s.get("duration") or 0),
            _clean_text(str(s.get("text") or "")))
        for s in segments
    ]
    cues = [c for c in cues if c.text]
    if not cues:
        return None
    lang = str(data.get("lang") or "")
    log.info("supadata: %d segments, lang=%s for %s", len(cues), lang, video_url)
    return cues, Track(origin="supadata", lang=lang, url=url, ext="json")


def _subproxy_get(url: str, proxy: str | None) -> str | None:
    """GET the worker URL via curl.exe (schannel TLS).

    Cloudflare's browser-integrity check (error 1010) rejects the
    OpenSSL fingerprint of urllib/curl_cffi on *.workers.dev; Windows
    curl with schannel passes. Proxy is applied via --socks5-hostname.
    """
    cmd = ["curl.exe", "-sS", "-f", "--max-time", "60"]
    if proxy:
        p = urllib.parse.urlparse(proxy)
        cmd += ["--socks5-hostname", f"{p.hostname}:{p.port}"]
    cmd.append(url)
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=90)
    except Exception as exc:
        log.warning("subproxy curl failed: %s", exc)
        return None
    if res.returncode != 0:
        log.warning(
            "subproxy curl rc=%s: %s", res.returncode, res.stderr[:200]
        )
        return None
    return res.stdout.decode("utf-8", errors="replace")


def fetch_subproxy(
    track: Track, base_url: str, proxy: str | None = None
) -> tuple[list[Cue], Track] | None:
    """Fetch the chosen YouTube track through a CF-worker proxy (FR-031).

    The worker fetches the timedtext URL server-side from a Cloudflare
    edge IP, bypassing IP-scoped timedtext bans. Same track object is
    returned with via='subproxy'; auto-sub dedup still applies.
    """
    body = _subproxy_get(
        f"{base_url}?u={urllib.parse.quote(track.url, safe='')}", proxy
    )
    if body is None:
        return None
    try:
        cues = parse_track_payload(body, track.ext)
    except Exception as exc:
        log.warning("subproxy payload parse failed: %s", exc)
        return None
    if track.origin == "auto":
        cues = dedup_auto(cues)
    if not cues:
        return None
    log.info(
        "subproxy: %d cues, %s %s track", len(cues), track.origin, track.lang
    )
    return cues, replace(track, via="subproxy")


def _ban_file(config) -> "Path | None":
    """Marker file recording a YouTube CDN (timedtext) ban (FR-030)."""
    if config is None:
        return None
    from pathlib import Path

    return Path(config.media_dir) / "yt_cdn_ban.json"


def _cdn_ban_active(config) -> bool:
    """True when the timedtext ban marker exists and has not expired."""
    f = _ban_file(config)
    if f is None or not f.exists():
        return False
    try:
        until = float(json.loads(f.read_text()).get("until") or 0)
    except Exception:
        return False
    return until > time.time()


def _mark_cdn_ban(config) -> None:
    """Mark the CDN banned until now + yt_retry_after_hours (re-probe then)."""
    f = _ban_file(config)
    if f is None:
        return
    ttl = getattr(config, "yt_retry_after_hours", 1.0) * 3600
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"until": time.time() + ttl}))
        log.info("marked yt CDN ban for %.0fs", ttl)
    except OSError:
        pass


def _alt_providers(
    video_url: str,
    track: "Track | None",
    config,
    proxy: str | None = None,
    allow_supadata: bool = True,
) -> "tuple[list[Cue], Track] | None":
    """Alternative subtitle sources when the YouTube path fails (FR-030/031).

    CF worker first (needs the picked track's timedtext URL — free),
    then Supadata (paid quota). allow_supadata=False keeps Supadata as
    an outside last resort when the local ASR path is available (FR-033).
    """
    base = getattr(config, "subproxy_url", None) if config else None
    if track is not None and base:
        via_proxy = fetch_subproxy(track, base, proxy)
        if via_proxy is not None:
            return via_proxy
    key = getattr(config, "supadata_key", None) if config else None
    if key and allow_supadata:
        via_supadata = fetch_supadata(video_url, key, config.supadata_url)
        if via_supadata is not None:
            return via_supadata
    return None


def fetch_subs(
    video_url: str,
    proxy: str | None,
    config=None,
    allow_supadata: bool = True,
) -> tuple[list[Cue], Track] | None:
    """Full subtitle path: metadata -> track pick -> fetch -> parse/dedup.

    Returns (cues, track) or None when no suitable track exists (FT-5).

    Intentionally anonymous (FR-028): authenticated sessions get served
    SABR-only/experimental format sets — subtitle and media paths stay
    cookie-free; cookies are used only where auth is required (private
    playlist resolve, drain removal).

    On YouTube-path failure falls back to CF worker / Supadata when
    configured (FR-030/031); 'no tracks' still goes straight to the
    whisper fallback.

    A timedtext 429 marks the CDN banned (marker file): while active the
    track download is skipped but metadata/track-pick still run — their
    URLs feed the CF-worker path (FR-031).
    """
    if _cdn_ban_active(config):
        log.info("yt CDN ban marker active, skipping track download")
        try:
            info = get_video_info(video_url, proxy)
            track = pick_track(info)
        except SubtitleError:
            track = None
        if track is None:
            return None
        alt = _alt_providers(video_url, track, config, proxy, allow_supadata)
        if alt is not None:
            return alt
        raise SubtitleError("youtube CDN banned (timedtext 429)")
    track = None
    try:
        info = get_video_info(video_url, proxy)
        track = pick_track(info)
        if track is None:
            log.info("no ru/en subtitle tracks for %s", video_url)
            return None
        log.info("picked %s %s track (%s)", track.origin, track.lang, track.ext)
        body = fetch_track_text(track, proxy, config)
        cues = parse_track_payload(body, track.ext)
        if track.origin == "auto":
            cues = dedup_auto(cues)
        if not cues:
            raise SubtitleError(
                f"subtitle track {track.lang} parsed to zero cues"
            )
        return cues, track
    except SubtitleError as exc:
        if "429" in str(exc):
            _mark_cdn_ban(config)
        alt = _alt_providers(video_url, track, config, proxy, allow_supadata)
        if alt is not None:
            return alt
        raise
