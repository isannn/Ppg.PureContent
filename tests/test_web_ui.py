"""FR-034: Jinja UI — partials, control endpoint, static."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from purecontent import db
from purecontent.web.app import create_app


class _Cfg:
    pg_conn = "fake"
    media_dir = Path("media")


def _app(monkeypatch) -> TestClient:
    monkeypatch.setattr(
        db, "status_matrix", lambda c: [("video", "extracted", 5)]
    )
    monkeypatch.setattr(db, "chunk_counts", lambda c: [("transcript", 1)])
    monkeypatch.setattr(db, "recent_runs", lambda c, n: [])
    monkeypatch.setattr(db, "top_failed_items", lambda c, n: [])
    monkeypatch.setattr(db, "inbox_count", lambda c: 0)
    monkeypatch.setattr(
        db, "inbox_page",
        lambda c, **kw: (
            [{"id": 11, "kind": "post", "ext_id": "m1", "title": "inbox post",
              "status": "new", "ts": None, "source_id": 5, "source_ref": "tg"}],
            1,
        ),
    )
    monkeypatch.setattr(db, "list_runs", lambda c, **kw: [])
    monkeypatch.setattr(
        db, "items_page",
        lambda c, **kw: (
            [{"id": 7, "kind": "video", "ext_id": "abc", "title": "t7",
              "status": "new", "published_at": None, "source_id": 31,
              "source_ref": "WL"}],
            1,
        ),
    )
    monkeypatch.setattr(db, "item_detail", lambda c, i: None)
    monkeypatch.setattr(db, "get_conn", lambda dsn: MagicMock())
    return TestClient(create_app(_Cfg()))


def test_static_assets_served(monkeypatch) -> None:
    client = _app(monkeypatch)
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/htmx.min.js").status_code == 200


def test_items_partial(monkeypatch) -> None:
    client = _app(monkeypatch)
    r = client.get("/partials/items?kind=&status=new&source_id=&q=")
    assert r.status_code == 200
    assert 'href="/items/7"' in r.text
    assert "<html" not in r.text  # fragment, not a page


def test_run_status_partial_idle(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(db, "get_conn", lambda dsn: MagicMock())
    cfg = _Cfg()
    cfg.media_dir = tmp_path
    client = TestClient(create_app(cfg))
    r = client.get("/partials/run_status")
    assert r.status_code == 200 and "idle" in r.text


def test_run_status_partial_running(monkeypatch, tmp_path) -> None:
    (tmp_path / ".run.lock").write_text("pid=1 time=1\n")
    cfg = _Cfg()
    cfg.media_dir = tmp_path
    client = TestClient(create_app(cfg))
    r = client.get("/partials/run_status")
    assert r.status_code == 200
    assert "pipeline running" in r.text and "pid=1" in r.text


def test_run_rejects_bad_stage(monkeypatch, tmp_path) -> None:
    cfg = _Cfg()
    cfg.media_dir = tmp_path
    client = TestClient(create_app(cfg))
    r = client.post("/run", data={"stages": "nonsense"})
    assert r.status_code == 400


def test_run_source_limits_stage_set(monkeypatch, tmp_path) -> None:
    cfg = _Cfg()
    cfg.media_dir = tmp_path
    client = TestClient(create_app(cfg))
    r = client.post("/run", data={"stages": "scan", "source_id": "31"})
    assert r.status_code == 400


def test_run_lock_conflict(monkeypatch, tmp_path) -> None:
    (tmp_path / ".run.lock").write_text("pid=1\n")
    cfg = _Cfg()
    cfg.media_dir = tmp_path
    client = TestClient(create_app(cfg))
    r = client.post("/run", data={"stages": "scan"})
    assert r.status_code == 409


def test_dashboard_layout(monkeypatch) -> None:
    client = _app(monkeypatch)
    r = client.get("/")
    assert r.status_code == 200
    assert "/static/app.css" in r.text and "htmx.min.js" in r.text
    assert "/partials/run_status" in r.text


# --- FR-035 inbox -------------------------------------------------------------


def test_inbox_page_renders(monkeypatch) -> None:
    client = _app(monkeypatch)
    r = client.get("/inbox")
    assert r.status_code == 200
    assert "inbox post" in r.text
    assert 'action="/inbox/process"' in r.text
    assert 'action="/inbox/skip"' in r.text
    assert "/inbox" in r.text  # nav link


def test_inbox_partial_is_fragment(monkeypatch) -> None:
    client = _app(monkeypatch)
    r = client.get("/partials/inbox?kind=&source_id=")
    assert r.status_code == 200
    assert 'href="/items/11"' in r.text
    assert "<html" not in r.text


def test_inbox_skip_moves_items(monkeypatch) -> None:
    moved = []
    monkeypatch.setattr(
        db, "triage_inbox_transition",
        lambda c, ids, target: moved.append((list(ids), target)) or list(ids),
    )
    client = _app(monkeypatch)
    r = client.post("/inbox/skip", data={"ids": ["11", "12"]},
                    follow_redirects=False)
    assert r.status_code == 303
    assert moved == [([11, 12], "skipped")]


def test_inbox_process_spawns(monkeypatch, tmp_path) -> None:
    spawned = []
    monkeypatch.setattr(
        db, "triage_inbox_transition", lambda c, ids, target: list(ids)
    )
    monkeypatch.setattr(db, "inbox_count", lambda c: 0)
    monkeypatch.setattr(db, "get_conn", lambda dsn: MagicMock())
    import purecontent.web.app as webapp

    monkeypatch.setattr(webapp, "_spawn", lambda cmd: spawned.append(cmd))
    cfg = _Cfg()
    cfg.media_dir = tmp_path
    client = TestClient(create_app(cfg))
    r = client.post("/inbox/process", data={"ids": ["11"]},
                    follow_redirects=False)
    assert r.status_code == 303
    assert len(spawned) == 1
    assert "process --item 11" in spawned[0]


def test_inbox_process_nothing_moved_no_spawn(monkeypatch, tmp_path) -> None:
    spawned = []
    monkeypatch.setattr(db, "triage_inbox_transition", lambda c, ids, target: [])
    monkeypatch.setattr(db, "get_conn", lambda dsn: MagicMock())
    import purecontent.web.app as webapp

    monkeypatch.setattr(webapp, "_spawn", lambda cmd: spawned.append(cmd))
    cfg = _Cfg()
    cfg.media_dir = tmp_path
    client = TestClient(create_app(cfg))
    r = client.post("/inbox/process", data={"ids": ["11"]},
                    follow_redirects=False)
    assert r.status_code == 303
    assert spawned == []  # double-submit is a no-op


def test_inbox_process_htmx_redirect_header(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(db, "triage_inbox_transition", lambda c, ids, target: [])
    monkeypatch.setattr(db, "get_conn", lambda dsn: MagicMock())
    cfg = _Cfg()
    cfg.media_dir = tmp_path
    client = TestClient(create_app(cfg))
    r = client.post("/inbox/skip", data={"ids": ["11"]},
                    headers={"hx-request": "true"})
    assert r.status_code == 200
    assert r.headers.get("hx-redirect") == "/inbox"
