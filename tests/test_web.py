from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from purecontent import db
from purecontent.web.app import create_app
from purecontent.web.html import badge, esc, table


class _Cfg:
    pg_conn = "fake"
    media_dir = Path("media")


def _app(monkeypatch) -> TestClient:
    """App with db helpers stubbed — no real PG needed."""
    monkeypatch.setattr(
        db, "status_matrix", lambda c: [("video", "extracted", 5), ("post", "new", 10)]
    )
    monkeypatch.setattr(db, "chunk_counts", lambda c: [("transcript", 100)])
    monkeypatch.setattr(db, "recent_runs", lambda c, n: [])
    monkeypatch.setattr(db, "top_failed_items", lambda c, n: [])
    monkeypatch.setattr(db, "list_runs", lambda c, **kw: [])
    monkeypatch.setattr(
        db, "items_page",
        lambda c, **kw: (
            [{"id": 1, "kind": "post", "ext_id": "7", "title": "t",
              "status": "new", "published_at": None, "source_id": 1,
              "source_ref": "@x"}],
            1,
        ),
    )
    monkeypatch.setattr(db, "item_detail", lambda c, i: None)
    monkeypatch.setattr(db, "get_conn", lambda dsn: MagicMock())
    return TestClient(create_app(_Cfg()))


def test_html_helpers() -> None:
    assert esc("<b>") == "&lt;b&gt;"
    assert "failed" in badge("failed")
    assert "<table>" in table(["a"], [["1"]])


def test_dashboard(monkeypatch) -> None:
    client = _app(monkeypatch)
    r = client.get("/")
    assert r.status_code == 200
    assert "items" in r.text and "transcript" in r.text


def test_items_page(monkeypatch) -> None:
    client = _app(monkeypatch)
    r = client.get("/items?kind=post&page=0")
    assert r.status_code == 200
    assert "item 1" not in r.text  # id is linked, title shown
    assert 'href="/items/1"' in r.text


def test_item_not_found(monkeypatch) -> None:
    client = _app(monkeypatch)
    r = client.get("/items/999")
    assert r.status_code == 404


def test_runs_page(monkeypatch) -> None:
    client = _app(monkeypatch)
    r = client.get("/runs")
    assert r.status_code == 200 and "runs" in r.text
