"""Pipeline orchestration: one full pass over all stages (FR-011).

`run` is meant for OS schedulers (Task Scheduler / cron) — it is
not a daemon. Stage functions are the same run_* helpers the CLI
commands use.
"""

from __future__ import annotations

import logging
import os
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

LOCK_NAME = ".run.lock"


class LockBusy(RuntimeError):
    """Another `run` holds the pipeline lock."""


class PipelineFailed(RuntimeError):
    """At least one stage ended in error."""


class RunLock:
    """MEDIA_DIR/.run.lock — O_EXCL guard against overlapping runs (FT-5)."""

    def __init__(self, media_dir: Path, force: bool = False) -> None:
        self.path = Path(media_dir) / LOCK_NAME
        self.force = force
        self._acquired = False

    def __enter__(self) -> RunLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.force:
            self.path.unlink(missing_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            raise LockBusy(f"lock exists: {self.path} (use --force to override)") from exc
        with os.fdopen(fd, "w") as fh:
            fh.write(f"pid={os.getpid()} time={time.time():.0f}\n")
        self._acquired = True
        return self

    def __exit__(self, *exc_info) -> None:
        if self._acquired:
            self.path.unlink(missing_ok=True)


StageFn = Callable[[Any, Any, int | None], Any]


def _stage_sync(conn, config, _limit):
    """Re-resolve all enabled yt_* sources (same as `sources sync`)."""
    from .cli import _sources_sync

    rc = _sources_sync(conn, None, config)
    if rc != 0:
        raise RuntimeError("one or more sources failed to sync")


def _stage_scan(conn, config, _limit):
    return __import__("purecontent.ingest.books", fromlist=["run_scan"]).run_scan(
        conn, config
    )


def _stage_subscope(conn, config, _limit):
    if not config.subscope_conn:
        return "skipped:no SUBSCOPE_CONN"
    from . import db
    from .ingest import subscope

    sconn = db.get_conn(config.subscope_conn)
    try:
        return subscope.run_import(conn, sconn)
    finally:
        sconn.close()


def _stage_transcripts(conn, config, limit):
    from .extract import transcripts

    return transcripts.run_extract(conn, config, limit=limit)


def _stage_frames(conn, config, limit):
    from .extract import frames

    return frames.run_frames(conn, config, limit=limit)


def _stage_chapters(conn, config, limit):
    from .extract import chapters

    return chapters.run_chapters(conn, config, limit=limit)


def _stage_summarize(conn, config, limit):
    from .summarize import summarize

    return summarize.run_summarize(conn, config, limit=limit)


def _stage_drain(conn, config, limit):
    """Remove processed items from drain-enabled WL sources (FR-028)."""
    from . import db
    from .ingest import drain

    if not db.items_for_drain(conn, limit=1):
        return "skipped:no drain-eligible items"
    return drain.run_drain(conn, config, limit=limit)


STAGES: "OrderedDict[str, StageFn]" = OrderedDict(
    [
        ("sync", _stage_sync),
        ("scan", _stage_scan),
        ("subscope", _stage_subscope),
        ("transcripts", _stage_transcripts),
        ("frames", _stage_frames),
        ("chapters", _stage_chapters),
        ("summarize", _stage_summarize),
        ("drain", _stage_drain),
    ]
)


def select_stages(
    only: str | None = None, skip: str | None = None
) -> list[str]:
    """Stage names after --only/--skip filtering; validates names (FT-2)."""
    names = list(STAGES)
    if only:
        wanted = [s.strip() for s in only.split(",") if s.strip()]
        unknown = [s for s in wanted if s not in STAGES]
        if unknown:
            raise ValueError(f"unknown stages: {unknown} (known: {names})")
        names = [n for n in names if n in wanted]
    if skip:
        unwanted = {s.strip() for s in skip.split(",") if s.strip()}
        unknown = unwanted - set(STAGES)
        if unknown:
            raise ValueError(f"unknown stages: {sorted(unknown)} (known: {names})")
        names = [n for n in names if n not in unwanted]
    return names


def run_pipeline(
    conn,
    config,
    only: str | None = None,
    skip: str | None = None,
    limit: int | None = None,
    force: bool = False,
    dry: bool = False,
) -> dict[str, str]:
    """Execute pipeline stages; returns {stage: outcome} (FT-1/3/4)."""
    names = select_stages(only, skip)
    if dry:
        print("pipeline stages:", ", ".join(names) or "(none)")
        return {n: "dry" for n in names}
    outcomes: dict[str, str] = {}
    failed = False
    with RunLock(config.media_dir, force=force):
        for name in names:
            t0 = time.monotonic()
            log.info("stage %s: start", name)
            try:
                result = STAGES[name](conn, config, limit)
                outcome = (
                    result
                    if isinstance(result, str) and result.startswith("skipped")
                    else "ok"
                )
            except Exception as exc:
                outcome = f"error:{exc}"
                failed = True
                log.error("stage %s failed: %s", name, exc)
            sec = time.monotonic() - t0
            outcomes[name] = outcome
            print(f"{name}\t{outcome}\t{sec:.1f}s")
        print(f"\nresult: {'ERROR' if failed else 'OK'}")
    if failed:
        raise PipelineFailed(
            "; ".join(f"{n}={o}" for n, o in outcomes.items() if o.startswith("error"))
        )
    return outcomes
