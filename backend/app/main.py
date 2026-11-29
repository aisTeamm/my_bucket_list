from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles

from app import rebalance, road, routes as vrp, sites, stock, weather
from app.predictor import Predictor

SEOUL = ZoneInfo("Asia/Seoul")
app = FastAPI(title="공공자전거 수요 예측·재배치")
predictor = Predictor()
SITES = sites.load(sites.RESOURCES / "sites.json")  # build_sites.py 결과, 시작 시 1회


def _now() -> datetime:
    return datetime.now(SEOUL).replace(tzinfo=None)


def _hour(ts: datetime | None) -> datetime:
    if ts is None:
        return (_now() + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    if ts.tzinfo is not None:
        ts = ts.astimezone(SEOUL).replace(tzinfo=None)
    return ts.replace(minute=0, second=0, microsecond=0)


def weather_overrides(temp: float | None = Query(None, ge=-40, le=50, allow_inf_nan=False),
                      rain: float | None = Query(None, ge=0, le=300, allow_inf_nan=False),
                      wind: float | None = Query(None, ge=0, le=60, allow_inf_nan=False),
                      humidity: float | None = Query(None, ge=0, le=100, allow_inf_nan=False)) -> dict:
    return dict(temp=temp, rain=rain, wind=wind, humidity=humidity)


def _weather(ts: datetime, overrides: dict) -> dict:
    try:
        return weather.resolve_weather(ts, overrides)
    except weather.WeatherUnavailable:
        raise HTTPException(503, "weather unavailable")
    except weather.WeatherOutOfRange:
        raise HTTPException(422, "no forecast for this time; give temp, rain, wind, humidity")


@app.get("/api/stations")
def stations():
    return predictor.stations()


@app.get("/api/predictions")
def predictions(ts: datetime | None = None, w: dict = Depends(weather_overrides)):
    ts = _hour(ts)
    wx = _weather(ts, w)
    return dict(ts=ts.isoformat(), weather=wx, predictions=predictor.predict(ts, wx))


@app.get("/api/rebalance")
def rebalance_plan(ts: datetime | None = None, w: dict = Depends(weather_overrides), routes: bool = True,
                   trucks: int = Query(vrp.TRUCKS, ge=1, le=5), capacity: int = Query(vrp.CAPACITY, ge=5, le=40)):
    now, ts = _now(), _hour(ts)
    try:
        live = stock.get_stock()
    except stock.StockUnavailable:
        raise HTTPException(503, "stock unavailable")
    rent: dict[int, float] = {}
    ret: dict[int, float] = {}
    for hour, k in rebalance.hour_weights(now, ts):
        for p in predictor.predict(hour, _weather(hour, w)):
            rent[p["station_id"]] = rent.get(p["station_id"], 0.0) + k * p["rent"]
            ret[p["station_id"]] = ret.get(p["station_id"], 0.0) + k * p["ret"]
    rows = []
    for s in predictor.stations():
        sid, cur = s["station_id"], live.get(s["station_id"])
        docks = (cur and cur["docks"]) or s["n_docks"]
        expected = cur["bikes"] - rent[sid] + ret[sid] if cur else None
        rows.append(dict(station_id=sid, name=cur.get("name") if cur else None, lat=s["lat"], lon=s["lon"], docks=docks,
                         bikes=cur["bikes"] if cur else None, rent=rent[sid], ret=ret[sid],
                         expected=expected, status=rebalance.status(expected, docks)))
    moves = rebalance.plan_moves(rows)
    coords = {r["station_id"]: (r["lat"], r["lon"]) for r in rows}
    plan = vrp.plan_routes(moves, coords, trucks, capacity) if routes else {"routes": [], "dropped": 0, "failed": False}
    with ThreadPoolExecutor(5) as ex:  # 트럭별 길찾기를 동시에
        roads = list(ex.map(lambda r: road.road_path([coords[s["station_id"]] for s in r["stops"]]), plan["routes"]))
    for r, rd in zip(plan["routes"], roads):
        r["path"] = rd and rd["path"]  # None이면 화면에서 직선으로
        if rd:
            r["distance_km"] = rd["distance_km"]
    return dict(ts=ts.isoformat(), now=now.isoformat(timespec="seconds"), weather=_weather(ts, w),
                stations=[{k: r[k] for k in ("station_id", "name", "bikes", "docks", "rent", "ret", "expected", "status")}
                          for r in rows],
                moves=moves, trucks=trucks, capacity=capacity, **plan)


@app.get("/api/sites")
def site_candidates():
    if SITES is None:
        raise HTTPException(503, "sites not built")
    return SITES


# 배포: 빌드된 프론트(frontend/dist)를 같은 서버에서 서빙. API 라우트 뒤에 둬야 /api 가 가려지지 않는다.
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.is_dir():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")
