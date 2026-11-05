from __future__ import annotations

from pathlib import Path

import pytest

from purecontent.install import cron_line, schtasks_cmd


def test_schtasks_cmd() -> None:
    cmd = schtasks_cmd("PureContent", "daily", "03:00", Path("C:/p"))
    assert cmd[1] == "/Create" and cmd[3] == "PureContent"
    assert "DAILY" in cmd and "03:00" in cmd
    assert any("purecontent run" in c for c in cmd)
    assert cmd[-1] == "/F"


def test_cron_line() -> None:
    line = cron_line("daily", "03:30", Path("/p"))
    assert line.startswith("30 03 * * *") and f"cd {Path('/p')}" in line
    assert line.endswith("# purecontent")


def test_bad_schedule() -> None:
    with pytest.raises(ValueError):
        schtasks_cmd("x", "minutely", "00:00", Path("/p"))
    with pytest.raises(ValueError):
        cron_line("minutely", "00:00", Path("/p"))


def test_parser_install() -> None:
    from purecontent.cli import build_parser

    p = build_parser()
    a = p.parse_args(["install", "--schedule", "hourly", "--time", "04:15"])
    assert a.schedule == "hourly" and a.time_str == "04:15"
    a = p.parse_args(["install", "--uninstall"])
    assert a.uninstall
