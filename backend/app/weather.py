"""서울 시간별 날씨. 기본은 Open-Meteo 예보(키 불필요), 쿼리로 준 값이 우선.

기상청 단기예보 키를 받으면 fetch_forecast만 바꾸면 된다.
"""
import time
from datetime import datetime

import httpx

KEYS = ("temp", "rain", "wind", "humidity")
URL = "https://api.open-meteo.com/v1/forecast"
PARAMS = dict(latitude=37.5714, longitude=126.9658, timezone="Asia/Seoul", wind_speed_unit="ms", forecast_days=3,
              hourly="temperature_2m,precipitation,wind_speed_10m,relative_humidity_2m")
_cache: dict = {"at": 0.0, "data": None, "failed_at": None}
RETRY_AFTER = 60  # 실패 후 이 시간(초) 동안은 바로 실패를 돌려준다


class WeatherUnavailable(Exception):
    pass


class WeatherOutOfRange(Exception):
    pass


def fetch_forecast() -> dict[datetime, dict]:
    if _cache["data"] is None or time.monotonic() - _cache["at"] > 3600:
        h = httpx.get(URL, params=PARAMS, timeout=3).raise_for_status().json()["hourly"]
        cols = zip(h["time"], h["temperature_2m"], h["precipitation"], h["wind_speed_10m"], h["relative_humidity_2m"])
        _cache["data"] = {datetime.fromisoformat(t): dict(zip(KEYS, v)) for t, *v in cols if None not in v}
        _cache["at"] = time.monotonic()
    return _cache["data"]


def resolve_weather(ts: datetime, overrides: dict) -> dict:
    given = {k: float(v) for k, v in overrides.items() if k in KEYS and v is not None}
    if len(given) == len(KEYS):
        return {**given, "source": "manual"}
    failed = _cache["failed_at"]
    if failed is not None and time.monotonic() - failed < RETRY_AFTER:
        raise WeatherUnavailable
    try:
        fc = fetch_forecast()
    except Exception as e:
        _cache["failed_at"] = time.monotonic()
        raise WeatherUnavailable from e
    _cache["failed_at"] = None
    if ts not in fc:
        raise WeatherOutOfRange
    return {**{k: float(v) for k, v in fc[ts].items()}, **given, "source": "open-meteo"}
