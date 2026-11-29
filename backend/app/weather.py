"""서울 시간별 날씨. 기상청 단기예보(KMA_API_KEY) → 실패하면 Open-Meteo(키 불필요). 쿼리로 준 값이 우선.

기상청 키는 쿼리 문자열에 들어가므로 예외·로그에 URL이 남지 않게 한다.
"""
import logging
import os
import re
import time
from datetime import datetime, timedelta

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx는 INFO로 요청 URL(=키)을 찍는다

KEYS = ("temp", "rain", "wind", "humidity")
URL = "https://api.open-meteo.com/v1/forecast"
PARAMS = dict(latitude=37.5714, longitude=126.9658, timezone="Asia/Seoul", wind_speed_unit="ms", forecast_days=3,
              hourly="temperature_2m,precipitation,wind_speed_10m,relative_humidity_2m")
KMA_URL = "http://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
KMA_GRID = dict(nx=60, ny=127)  # 서울 ASOS 108(송월동) 격자, 학습 날씨와 같은 위치
KMA_CAT = {"TMP": "temp", "PCP": "rain", "WSD": "wind", "REH": "humidity"}
KMA_BASES = (2, 5, 8, 11, 14, 17, 20, 23)  # 발표 시각, 각 10분 뒤 공개
_cache: dict = {"at": 0.0, "data": None, "failed_at": None}
RETRY_AFTER = 60  # 실패 후 이 시간(초) 동안은 바로 실패를 돌려준다


class WeatherUnavailable(Exception):
    pass


class WeatherOutOfRange(Exception):
    pass


def open_meteo() -> dict[datetime, dict]:
    h = httpx.get(URL, params=PARAMS, timeout=3).raise_for_status().json()["hourly"]
    cols = zip(h["time"], h["temperature_2m"], h["precipitation"], h["wind_speed_10m"], h["relative_humidity_2m"])
    return {datetime.fromisoformat(t): {**dict(zip(KEYS, v)), "source": "open-meteo"}
            for t, *v in cols if None not in v}


def parse_pcp(v: str) -> float:
    """기상청 1시간 강수량 문자열 → mm. '강수없음'=0, '1mm 미만'=0.5, 범위는 아랫값."""
    if "없음" in v:
        return 0.0
    if "미만" in v:
        return 0.5
    return float(re.match(r"[\d.]+", v).group())


def kma_base(now: datetime) -> tuple[str, str]:
    """공개된 최신 발표의 바로 이전 발표. 최신 발표는 다음 시간대부터라 현재 시간대가 빠지기 때문."""
    t = now - timedelta(minutes=10)
    hs = [h for h in KMA_BASES if h <= t.hour]
    latest = (t.replace(hour=hs[-1]) if hs else (t - timedelta(days=1)).replace(hour=23)).replace(minute=0)
    b = latest - timedelta(hours=3)
    return b.strftime("%Y%m%d"), b.strftime("%H00")


def kma_rows(items: list[dict]) -> dict[datetime, dict]:
    rows: dict[datetime, dict] = {}
    for it in items:
        k = KMA_CAT.get(it["category"])
        if k:
            ts = datetime.strptime(it["fcstDate"] + it["fcstTime"], "%Y%m%d%H%M")
            rows.setdefault(ts, {})[k] = parse_pcp(it["fcstValue"]) if k == "rain" else float(it["fcstValue"])
    return {ts: {**r, "source": "kma"} for ts, r in rows.items() if len(r) == len(KEYS)}


def kma() -> dict[datetime, dict]:
    d, t = kma_base(datetime.now())  # ponytail: 서버 시계가 KST라고 가정, 해외 서버면 ZoneInfo("Asia/Seoul")
    j = httpx.get(KMA_URL, timeout=5, params=dict(serviceKey=os.environ["KMA_API_KEY"], pageNo=1, numOfRows=1000,
                                                    dataType="JSON", base_date=d, base_time=t, **KMA_GRID)).json()
    if j["response"]["header"]["resultCode"] != "00":
        raise ValueError("kma error")
    return kma_rows(j["response"]["body"]["items"]["item"])


def fetch_forecast() -> dict[datetime, dict]:
    if _cache["data"] is None or time.monotonic() - _cache["at"] > 3600:
        try:
            data = kma()  # 기본: 기상청 (공식 출처, 학교망에서 Open-Meteo가 자주 끊김)
        except Exception:
            data = open_meteo()  # 키가 없거나 기상청 실패 시. 이것도 실패하면 예외가 그대로 올라간다
        _cache.update(data=data, at=time.monotonic())
    return _cache["data"]


def resolve_weather(ts: datetime, overrides: dict) -> dict:
    given = {k: float(v) for k, v in overrides.items() if k in KEYS and v is not None}
    if len(given) == len(KEYS):
        return {**given, "source": "manual"}
    failed = _cache["failed_at"]
    if failed is not None and time.monotonic() - failed < RETRY_AFTER:
        raise WeatherUnavailable
    fc = None
    try:
        fc = fetch_forecast()
    except Exception:
        pass  # 원래 예외(키가 든 URL 포함)를 붙이지 않으려고 except 밖에서 올린다
    if fc is None:
        _cache["failed_at"] = time.monotonic()
        raise WeatherUnavailable
    _cache["failed_at"] = None
    if ts not in fc:
        raise WeatherOutOfRange
    return {**{k: float(fc[ts][k]) for k in KEYS}, **given, "source": fc[ts].get("source", "open-meteo")}
