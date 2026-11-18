from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query

from app import weather
from app.predictor import Predictor

SEOUL = ZoneInfo("Asia/Seoul")
app = FastAPI(title="따릉이 수요 예측")
predictor = Predictor()


def _hour(ts: datetime | None) -> datetime:
    if ts is None:
        ts = datetime.now(SEOUL) + timedelta(hours=1)
    if ts.tzinfo is not None:
        ts = ts.astimezone(SEOUL).replace(tzinfo=None)
    return ts.replace(minute=0, second=0, microsecond=0)


@app.get("/api/stations")
def stations():
    return predictor.stations()


@app.get("/api/predictions")
def predictions(ts: datetime | None = None,
                temp: float | None = Query(None, ge=-40, le=50, allow_inf_nan=False),
                rain: float | None = Query(None, ge=0, le=300, allow_inf_nan=False),
                wind: float | None = Query(None, ge=0, le=60, allow_inf_nan=False),
                humidity: float | None = Query(None, ge=0, le=100, allow_inf_nan=False)):
    ts = _hour(ts)
    try:
        w = weather.resolve_weather(ts, dict(temp=temp, rain=rain, wind=wind, humidity=humidity))
    except weather.WeatherUnavailable:
        raise HTTPException(503, "weather unavailable")
    except weather.WeatherOutOfRange:
        raise HTTPException(422, "no forecast for this time; give temp, rain, wind, humidity")
    return dict(ts=ts.isoformat(), weather=w, predictions=predictor.predict(ts, w))
