from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from purecontent.config import load_config
from purecontent.web.app import create_app


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app(load_config()))


def test_post_sources_add_toggle_retry(client: TestClient) -> None:
    r = client.post("/sources", data={
        "kind": "yt_video",
        "ref": "https://youtu.be/test_fr023",
        "title": "test source",
    })
    assert r.status_code in (200, 303)
    r2 = client.get("/api/v1/sources")
    src = [s for s in r2.json() if s["ref"] == "https://youtu.be/test_fr023"]
    assert src
    sid = src[0]["id"]
    r3 = client.post(f"/sources/{sid}/toggle")
    assert r3.status_code in (200, 303)
    r4 = client.post(f"/sources/{sid}/retry")
    assert r4.status_code in (200, 303)


def test_post_run_conflict_then_ok(client: TestClient) -> None:
    from pathlib import Path
    from purecontent.config import load_config

    cfg = load_config()
    lock = Path(cfg.media_dir) / ".run.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("pid=0 time=0\n")
    try:
        r = client.post("/run", data={"stages": "scan"})
        assert r.status_code == 409
    finally:
        lock.unlink(missing_ok=True)
    # free now — Popen will spawn real `purecontent run` (ok, runs in bg)
    r2 = client.post("/run", data={"stages": "scan"})
    assert r2.status_code in (200, 303)
