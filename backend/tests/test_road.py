import logging

import httpx
import pytest

from app import road

KEY = "test-secret-key"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_KEY", KEY)
    road._cache.clear()
    monkeypatch.setattr(road, "_failed_at", None)


def fake_post(calls):
    def post(url, json, headers, timeout):
        calls.append(json)
        pts = [json["origin"], *json.get("waypoints", []), json["destination"]]
        flat = [v for p in pts for v in (p["x"], p["y"])]
        body = {"routes": [{"result_code": 0, "summary": {"distance": 1000 * (len(pts) - 1)},
                            "sections": [{"roads": [{"vertexes": flat}]}]}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))
    return post


def test_road_path_follows_points(monkeypatch):
    calls = []
    monkeypatch.setattr(road.httpx, "post", fake_post(calls))
    out = road.road_path([(37.5, 126.9), (37.51, 126.91), (37.52, 126.92)])
    assert out["distance_km"] == 2.0
    assert out["path"] == [[37.5, 126.9], [37.51, 126.91], [37.52, 126.92]]
    assert len(calls) == 1 and calls[0]["origin"] == {"x": 126.9, "y": 37.5}


def test_long_route_is_split_and_joined(monkeypatch):
    calls = []
    monkeypatch.setattr(road.httpx, "post", fake_post(calls))
    pts = [(37.5 + i / 1000, 126.9) for i in range(40)]
    out = road.road_path(pts)
    assert len(calls) == 2  # 32점 + 9점(앞 구간 끝점부터)
    assert all(len(c.get("waypoints", [])) <= 30 for c in calls)
    assert out["distance_km"] == 39.0
    assert out["path"][0] == [37.5, 126.9] and out["path"][-1] == [37.539, 126.9]


def test_repeated_points_are_merged(monkeypatch):
    calls = []
    monkeypatch.setattr(road.httpx, "post", fake_post(calls))
    assert road.road_path([(37.5, 126.9), (37.5, 126.9)]) is None  # 한 점뿐이면 길찾기 없음
    road.road_path([(37.5, 126.9), (37.5, 126.9), (37.51, 126.91)])
    assert "waypoints" not in calls[0]


def test_cached(monkeypatch):
    calls = []
    monkeypatch.setattr(road.httpx, "post", fake_post(calls))
    pts = [(37.5, 126.9), (37.51, 126.91)]
    road.road_path(pts)
    road.road_path(pts)
    assert len(calls) == 1


def test_no_key_means_no_call(monkeypatch):
    monkeypatch.delenv("KAKAO_REST_KEY")
    monkeypatch.setattr(road.httpx, "post", lambda *a, **k: pytest.fail("called without key"))
    assert road.road_path([(37.5, 126.9), (37.51, 126.91)]) is None


def test_failure_returns_none_without_leaking_key(monkeypatch, caplog):
    def boom(url, json, headers, timeout):
        raise httpx.ConnectError(f"refused {headers}")
    monkeypatch.setattr(road.httpx, "post", boom)
    with caplog.at_level(logging.DEBUG):
        assert road.road_path([(37.5, 126.9), (37.51, 126.91)]) is None
        # 실패 직후에는 다시 부르지 않는다
        monkeypatch.setattr(road.httpx, "post", lambda *a, **k: pytest.fail("retried too soon"))
        assert road.road_path([(37.6, 126.9), (37.61, 126.91)]) is None
    assert KEY not in caplog.text


def test_bad_result_code_returns_none(monkeypatch):
    def post(url, json, headers, timeout):
        return httpx.Response(200, json={"routes": [{"result_code": 104, "result_msg": "too close"}]},
                              request=httpx.Request("POST", url))
    monkeypatch.setattr(road.httpx, "post", post)
    assert road.road_path([(37.5, 126.9), (37.51, 126.91)]) is None
