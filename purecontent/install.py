"""install: register `purecontent run` in the OS scheduler (FR-022).

Windows — schtasks; Linux/macOS — crontab line with a
`# purecontent` marker so repeats stay idempotent.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_NAME = "PureContent"
_CRON_TAG = " # purecontent"

_SCHED_TO_SC = {"daily": "DAILY", "hourly": "HOURLY", "weekly": "WEEKLY"}
_SCHED_TO_CRON = {
    "daily": "MIN HH * * *",
    "hourly": "0 * * * *",
    "weekly": "MIN HH * * 0",
}


def schtasks_cmd(
    name: str, schedule: str, time_str: str, workdir: Path
) -> list[str]:
    """Build the schtasks /Create argv (pure)."""
    sc = _SCHED_TO_SC.get(schedule)
    if not sc:
        raise ValueError(f"unknown schedule: {schedule}")
    python = workdir / ".venv" / "Scripts" / "python.exe"
    tr = f'"{python}" -m purecontent run'
    return [
        "schtasks", "/Create", "/TN", name, "/SC", sc,
        "/ST", time_str, "/TR", tr, "/F",
    ]


def cron_line(schedule: str, time_str: str, workdir: Path) -> str:
    """Build the crontab line (pure)."""
    tpl = _SCHED_TO_CRON.get(schedule)
    if not tpl:
        raise ValueError(f"unknown schedule: {schedule}")
    hh, mm = time_str.split(":")
    tpl = tpl.replace("MIN", mm).replace("HH", hh)
    python = workdir / ".venv" / "bin" / "python"
    return f"{tpl} cd {workdir} && {python} -m purecontent run{_CRON_TAG}"


def install(
    schedule: str = "daily",
    time_str: str = "03:00",
    name: str = DEFAULT_NAME,
    dry: bool = False,
    workdir: Path | None = None,
) -> int:
    """Register the task; returns 0/1."""
    workdir = workdir or Path.cwd()
    if sys.platform == "win32":
        cmd = schtasks_cmd(name, schedule, time_str, workdir)
        print(" ".join(cmd))
        if not dry:
            r = subprocess.run(cmd, capture_output=True, text=True)
            print(r.stdout.strip() or r.stderr.strip())
            return r.returncode
        print("(dry — not registered)")
        return 0
    line = cron_line(schedule, time_str, workdir)
    print(line)
    if not dry:
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        lines = [l for l in cur.stdout.splitlines() if _CRON_TAG not in l]
        lines.append(line)
        subprocess.run(
            ["crontab", "-"], input="\n".join(lines) + "\n",
            text=True, check=True,
        )
        print("installed into crontab")
    else:
        print("(dry — not installed)")
    return 0


def uninstall(name: str = DEFAULT_NAME) -> int:
    """Remove the scheduled task (Windows/crontab)."""
    if sys.platform == "win32":
        r = subprocess.run(
            ["schtasks", "/Delete", "/TN", name, "/F"],
            capture_output=True, text=True,
        )
        print(r.stdout.strip() or r.stderr.strip())
        return r.returncode
    cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    lines = [l for l in cur.stdout.splitlines() if _CRON_TAG not in l]
    subprocess.run(
        ["crontab", "-"], input="\n".join(lines) + "\n",
        text=True, check=True,
    )
    print("removed from crontab")
    return 0
