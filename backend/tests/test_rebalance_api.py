from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import main, stock
from app.main import app

client = TestClient(app)
W = dict(temp=15, rain=0, wind=2, humidity=60)
NOW = datetime(2026, 5, 13, 7, 30)


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    monkeypatch.setattr(main, "_now", lambda: NOW)
    monkeypatch.setenv("SEOUL_API_KEY", "SECRETKEY")
    monkeypatch.delenv("KAKAO_REST_KEY", raising=False)  # 테스트에서 카카오를 부르지 않게


def test_rebalance_ok(monkeypatch):
    # 102: 거치대 15에 0대 → 부족, 103: 거치대 14에 40대 → 과잉 (둘은 약 80m 거리)
    monkeypatch.setattr(stock, "get_stock", lambda: {102: dict(bikes=0, docks=15, name="망원역 1번출구 앞"), 103: dict(bikes=40, docks=14), 104: dict(bikes=5, docks=0)})
    r = client.get("/api/rebalance", params=dict(ts="2026-05-13T08:00", **W))
    assert r.status_code == 200
    body = r.json()
    assert body["ts"] == "2026-05-13T08:00:00" and body["now"] == "2026-05-13T07:30:00"
    by = {s["station_id"]: s for s in body["stations"]}
    assert len(by) == 508
    assert by[102]["name"] == "망원역 1번출구 앞" and by[103]["name"] is None
    assert by[102]["status"] == "shortage" and by[103]["status"] == "surplus"
    assert all(s["status"] == "unknown" and s["expected"] is None for k, s in by.items() if k not in (102, 103, 104))
    assert by[104]["docks"] == {s["station_id"]: s for s in main.predictor.stations()}[104]["n_docks"] > 0
    assert abs(by[103]["expected"] - (40 - by[103]["rent"] + by[103]["ret"])) < 1e-6
    assert any(m["from_id"] == 103 and m["to_id"] == 102 for m in body["moves"])


def test_stock_failure_is_503_without_key(monkeypatch):
    def boom():
        raise stock.StockUnavailable("stock unavailable")
    monkeypatch.setattr(stock, "get_stock", boom)
    r = client.get("/api/rebalance", params=dict(ts="2026-05-13T08:00", **W))
    assert r.status_code == 503 and r.json()["detail"] == "stock unavailable"
    assert "SECRETKEY" not in r.text


def test_rebalance_routes(monkeypatch):
    monkeypatch.setattr(stock, "get_stock", lambda: {102: dict(bikes=0, docks=15), 103: dict(bikes=40, docks=14)})
    r = client.get("/api/rebalance", params=dict(ts="2026-05-13T08:00", trucks=1, capacity=5, **W))
    body = r.json()
    (route,) = body["routes"]
    assert body["dropped"] == 0 and body["failed"] is False and body["capacity"] == 5
    assert {s["station_id"] for s in route["stops"]} == {102, 103}
    assert max(s["load"] for s in route["stops"]) <= 5
    moved = sum(m["bikes"] for m in body["moves"])
    assert sum(s["bikes"] for s in route["stops"] if s["action"] == "drop") == moved


def test_rebalance_without_routes_and_bounds(monkeypatch):
    monkeypatch.setattr(stock, "get_stock", lambda: {102: dict(bikes=0, docks=15), 103: dict(bikes=40, docks=14)})
    r = client.get("/api/rebalance", params=dict(ts="2026-05-13T08:00", routes="false", **W))
    assert r.status_code == 200 and r.json()["routes"] == [] and r.json()["moves"]
    for bad in (dict(trucks=0), dict(trucks=6), dict(capacity=4), dict(capacity=41)):
        assert client.get("/api/rebalance", params=dict(ts="2026-05-13T08:00", **bad, **W)).status_code == 422


def test_rebalance_road_path(monkeypatch):
    monkeypatch.setattr(stock, "get_stock", lambda: {102: dict(bikes=0, docks=15), 103: dict(bikes=40, docks=14)})
    seen = []

    def fake(points):
        seen.append(points)
        return {"path": [list(p) for p in points], "distance_km": 9.87}
    monkeypatch.setattr(main.road, "road_path", fake)
    body = client.get("/api/rebalance", params=dict(ts="2026-05-13T08:00", **W)).json()
    assert body["routes"] and len(seen) == len(body["routes"])
    for r in body["routes"]:
        assert r["distance_km"] == 9.87 and len(r["path"]) == len(r["stops"])


def test_rebalance_without_road_falls_back(monkeypatch):
    monkeypatch.setattr(stock, "get_stock", lambda: {102: dict(bikes=0, docks=15), 103: dict(bikes=40, docks=14)})
    body = client.get("/api/rebalance", params=dict(ts="2026-05-13T08:00", **W)).json()
    assert body["routes"] and all(r["path"] is None for r in body["routes"])
