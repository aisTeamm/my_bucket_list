from fastapi.testclient import TestClient

from app import main

client = TestClient(main.app)


def test_sites_ok():
    r = client.get("/api/sites")
    assert r.status_code == 200
    body = r.json()
    assert body["new"] and body["expand"] and "r2" in body["model"] and body["source"]


def test_sites_not_built(monkeypatch):
    monkeypatch.setattr(main, "SITES", None)
    r = client.get("/api/sites")
    assert r.status_code == 503 and r.json()["detail"] == "sites not built"
