"""Watch Later drain — remove processed items from the playlist (FR-028).

The removal call is the same Innertube ``browse/edit_playlist`` the web
client sends, authorized by SAPISIDHASH built on the configured cookies.
Requests go through ``ydl.urlopen`` so proxy, cookies and timeout come
from the same yt-dlp setup as every other YouTube call; pacing is the
shared FR-015 throttle.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from .. import db
from ..config import Config
from ..extract.throttle import call_with_retry
from ..ytcookies import (
    YT_ORIGIN,
    cookie_opts,
    find_sapisid,
    load_cookiejar,
    sapisid_hash,
)

log = logging.getLogger(__name__)

WATCH_LATER_ID = "WL"
INNERTUBE_EDIT_URL = (
    "https://www.youtube.com/youtubei/v1/browse/edit_playlist?prettyPrint=false"
)
CLIENT_NAME = "WEB"
CLIENT_VERSION = "2.20241114.01.00"
SOCKET_TIMEOUT_SEC = 30


class DrainError(RuntimeError):
    """Clean user-facing drain failure (config or per-item removal)."""


def build_edit_payload(
    video_id: str, playlist_id: str = WATCH_LATER_ID
) -> dict[str, Any]:
    """Innertube edit_playlist body removing one video by its video id."""
    return {
        "context": {
            "client": {
                "clientName": CLIENT_NAME,
                "clientVersion": CLIENT_VERSION,
                "hl": "en",
            }
        },
        "playlistId": playlist_id,
        "actions": [
            {
                "action": "ACTION_REMOVE_VIDEO_BY_VIDEO_ID",
                "removedVideoId": video_id,
            }
        ],
    }


def is_absent_response(status: int | None, body: str) -> bool:
    """True when the error means 'video is already not in the playlist'."""
    if status != 400:
        return False
    text = body.lower()
    return "precondition" in text or "not in playlist" in text


def _edit_request(video_id: str, sapisid: str):
    from yt_dlp.networking import Request

    return Request(
        INNERTUBE_EDIT_URL,
        data=json.dumps(build_edit_payload(video_id)).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": sapisid_hash(sapisid),
            "X-YouTube-Client-Name": "1",
            "X-YouTube-Client-Version": CLIENT_VERSION,
            "Origin": YT_ORIGIN,
            "Referer": f"{YT_ORIGIN}/playlist?list={WATCH_LATER_ID}",
        },
    )


def remove_video(ydl, video_id: str, sapisid: str) -> str:
    """Remove one video from Watch Later.

    Returns 'removed' on HTTP 200, 'already_absent' when YouTube reports
    the video is not in the playlist (goal already met). Raises DrainError
    on any other failure.
    """
    from yt_dlp.networking import exceptions as net_exc

    try:
        with ydl.urlopen(_edit_request(video_id, sapisid)) as resp:
            resp.read()
        return "removed"
    except net_exc.HTTPError as exc:
        body = ""
        try:
            body = exc.response.read().decode("utf-8", "replace")
        except Exception:
            pass
        if is_absent_response(exc.status, body):
            return "already_absent"
        raise DrainError(
            f"edit_playlist HTTP {exc.status}: {body[:200]}"
        ) from exc
    except Exception as exc:
        raise DrainError(f"edit_playlist failed: {exc}") from exc


def _playlist_meta_removed(outcome: str) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "removed": True,
        "removed_at": db._now_iso(),
        "by": "innertube",
    }
    if outcome == "already_absent":
        meta["already_absent"] = True
    return meta


def run_drain(
    conn,
    config: Config,
    item_id: int | None = None,
    source_id: int | None = None,
    limit: int | None = None,
    dry: bool = False,
) -> dict[str, int]:
    """Remove eligible processed items from Watch Later; returns run stats."""
    items = db.items_for_drain(conn, item_id, source_id, limit)
    stats = {"eligible": len(items), "removed": 0, "already_absent": 0, "failed": 0}
    if dry:
        for it in items:
            print(f"{it['id']}\t{it['ext_id']}\t{it['title'] or ''}")
        return stats
    if not items:
        log.info("no items eligible for drain")
        return stats

    jar = load_cookiejar(config)
    sapisid = find_sapisid(jar)
    if not sapisid:
        raise DrainError(
            "cookies loaded but no SAPISID for youtube.com — "
            "export fresh cookies for an authenticated session"
        )

    import yt_dlp

    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": SOCKET_TIMEOUT_SEC,
        **cookie_opts(config),
    }
    if config.pc_proxy:
        opts["proxy"] = config.pc_proxy
    with yt_dlp.YoutubeDL(opts) as ydl:
        for item in items:
            try:
                outcome = call_with_retry(
                    lambda it=item: remove_video(ydl, it["ext_id"], sapisid),
                    config,
                    f"drain item {item['id']}",
                )
            except Exception as exc:
                stats["failed"] += 1
                db.patch_item_meta(
                    conn,
                    item["id"],
                    {"playlist": {"error": str(exc), "failed_at": db._now_iso()}},
                )
                log.error("drain item %s failed: %s", item["id"], exc)
                print(f"{item['id']}\tfailed\t{exc}")
                continue
            stats[outcome] += 1
            db.patch_item_meta(
                conn, item["id"], {"playlist": _playlist_meta_removed(outcome)}
            )
            log.info("drain item %s: %s", item["id"], outcome)
            print(f"{item['id']}\t{outcome}")
    return stats
