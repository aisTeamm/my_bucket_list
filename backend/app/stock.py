"""서울 열린데이터광장 따릉이 실시간 대여정보(bikeList).

인증키는 URL 경로에 들어가므로 예외·로그에 URL이 남지 않게 `from None`으로 끊는다.
"""
import logging
import os
import re
import time

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx는 INFO로 요청 URL(=키)을 찍는다

URL = "http://openapi.seoul.go.kr:8088/{key}/json/bikeList/{start}/{end}/"  # 서울 API는 http만 제공
PAGE = 1000
TTL, RETRY_AFTER = 60, 60
_cache: dict = {"at": 0.0, "data": None, "failed_at": None}
_ID = re.compile(r"\s*(\d+)\.")


class StockUnavailable(Exception):
    pass


def parse_station_id(name: str) -> int | None:
    m = _ID.match(name)
    return int(m.group(1)) if m else None


def station_name(name: str) -> str:
    """'102. 망원역 1번출구 앞' → '망원역 1번출구 앞'"""
    return _ID.sub("", name, count=1).strip()


def fetch_stock() -> dict[int, dict]:
    key = os.environ.get("SEOUL_API_KEY", "").strip()
    if not key:
        raise StockUnavailable("SEOUL_API_KEY not set")
    out, start = {}, 1
    while True:
        body = httpx.get(URL.format(key=key, start=start, end=start + PAGE - 1), timeout=5).raise_for_status().json()
        res = body.get("rentBikeStatus")
        if res is None or res.get("RESULT", {}).get("CODE") != "INFO-000":
            raise StockUnavailable("bad response")
        rows = res.get("row", [])
        for r in rows:
            sid = parse_station_id(r.get("stationName", ""))
            if sid is not None:
                out[sid] = dict(bikes=int(r["parkingBikeTotCnt"]), docks=int(r["rackTotCnt"]),
                                name=station_name(r["stationName"]))
        if len(rows) < PAGE:
            return out
        start += PAGE


def get_stock() -> dict[int, dict]:
    now = time.monotonic()
    if _cache["failed_at"] is not None and now - _cache["failed_at"] < RETRY_AFTER:
        raise StockUnavailable("recent failure")
    if _cache["data"] is not None and now - _cache["at"] < TTL:
        return _cache["data"]
    data = None
    try:
        data = fetch_stock()
    except Exception:
        pass  # 원래 예외(키가 든 URL 포함)를 새 예외에 붙이지 않으려고 except 밖에서 올린다
    if data is None:
        _cache["failed_at"] = now
        raise StockUnavailable("stock unavailable")
    _cache.update(at=now, data=data, failed_at=None)
    return data
