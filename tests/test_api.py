from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from purecontent.config import load_config
from purecontent.web.app import create_app


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app(load_config()))


def test_api_status(client: TestClient) -> None:
    r = client.get("/api/v1/status")
    assert r.status_code == 200
    d = r.json()
    assert "items" in d and "chunks" in d and "runs" in d
    assert isinstance(d["items"], list)


def test_api_sources(client: TestClient) -> None:
    r = client.get("/api/v1/sources")
    assert r.status_code == 200
    rows = r.json()
    assert isinstance(rows, list) and rows
    assert {"id", "kind", "ref", "items_count"} <= set(rows[0])


def test_api_items(client: TestClient) -> None:
    r = client.get("/api/v1/items", params={"kind": "post", "limit": 2})
    assert r.status_code == 200
    d = r.json()
    assert "total" in d and "items" in d
    assert len(d["items"]) <= 2


def test_api_item_detail(client: TestClient) -> None:
    r = client.get("/api/v1/items/1")
    assert r.status_code == 200
    d = r.json()
    assert "chunks" in d and "summaries" in d and "media" in d
    r = client.get("/api/v1/items/999999999")
    assert r.status_code == 404


def test_api_search(client: TestClient) -> None:
    r = client.get("/api/v1/search", params={"q": "закон", "limit": 3})
    assert r.status_code == 200
    assert "hits" in r.json()


def test_api_summaries(client: TestClient) -> None:
    r = client.get("/api/v1/summaries", params={"item_id": 1})
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_openapi(client: TestClient) -> None:
    assert client.get("/openapi.json").status_code == 200
