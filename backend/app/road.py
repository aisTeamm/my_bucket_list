"""트럭 경로를 실제 도로로 (카카오모빌리티 다중 경유지 길찾기, KAKAO_REST_KEY).

키는 Authorization 헤더로만 보낸다. 실패하면 None을 돌려주고(화면은 직선으로 대체),
원래 예외를 남기거나 다시 올리지 않는다.
"""
import logging
import os
import time

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)

URL = "https://apis-navi.kakaomobility.com/v1/waypoints/directions"
MAX_POINTS = 32  # 출발 + 경유지 30 + 도착
RETRY_AFTER = 60
log = logging.getLogger(__name__)
_cache: dict[tuple, dict | None] = {}  # ponytail: 무제한 dict, 오래 띄워 두면 크기 제한(lru) 필요
_failed_at: float | None = None


def _leg(pts: list[tuple[float, float]], key: str) -> tuple[list[list[float]], int] | None:
    xy = [{"x": lon, "y": lat} for lat, lon in pts]
    body = {"origin": xy[0], "destination": xy[-1], "priority": "RECOMMEND"}
    if len(xy) > 2:
        body["waypoints"] = xy[1:-1]
    r = httpx.post(URL, json=body, headers={"Authorization": f"KakaoAK {key}"}, timeout=3).raise_for_status()
    route = r.json()["routes"][0]
    if route.get("result_code") != 0:
        return None
    path = []
    for sec in route["sections"]:
        for rd in sec["roads"]:
            v = rd["vertexes"]
            path += [[v[i + 1], v[i]] for i in range(0, len(v), 2)]
    return path, route["summary"]["distance"]


def road_path(points: list[tuple[float, float]]) -> dict | None:
    """방문 순서대로의 좌표 → {"path": [[lat, lon], ...], "distance_km"}. 못 구하면 None."""
    global _failed_at
    pts = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
    key = os.environ.get("KAKAO_REST_KEY", "").strip()
    if len(pts) < 2 or not key:
        return None
    k = tuple(pts)
    if k in _cache:
        return _cache[k]
    if _failed_at is not None and time.monotonic() - _failed_at < RETRY_AFTER:
        return None
    path, meters = [], 0
    try:
        for s in range(0, len(pts) - 1, MAX_POINTS - 1):  # 구간 끝점이 다음 구간 출발점
            leg = _leg(pts[s:s + MAX_POINTS], key)
            if leg is None:
                _cache[k] = None
                return None
            path += leg[0]
            meters += leg[1]
    except Exception as e:  # 예외 메시지에 요청 정보가 섞일 수 있어 종류만 남긴다
        log.warning("kakao directions failed: %s", type(e).__name__)
        _failed_at = time.monotonic()
        return None
    _failed_at = None
    _cache[k] = out = {"path": path, "distance_km": round(meters / 1000, 2)}
    return out
