from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import weather
from app.main import app

client = TestClient(app)
FC = {datetime(2026, 11, 18, 18): dict(temp=8.0, rain=0.0, wind=3.0, humidity=50.0)}


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(weather, "_cache", {"at": 0.0, "data": None, "failed_at": None})


@pytest.fixture
def forecast(monkeypatch):
    calls = []

    def fake():
        calls.append(1)
        return FC
    monkeypatch.setattr(weather, "fetch_forecast", fake)
    return calls


def test_stations():
    assert len(client.get("/api/stations").json()) == 508


def test_manual_weather_skips_fetch(forecast):
    r = client.get("/api/predictions", params=dict(ts="2030-01-01T09:00", temp=0, rain=0, wind=1, humidity=40))
    assert r.status_code == 200
    assert r.json()["weather"]["source"] == "manual"
    assert forecast == []


def test_partial_override_and_truncation(forecast):
    r = client.get("/api/predictions", params=dict(ts="2026-11-18T18:30", rain=4))
    body = r.json()
    assert body["ts"] == "2026-11-18T18:00:00"
    assert body["weather"] == dict(temp=8.0, rain=4.0, wind=3.0, humidity=50.0, source="open-meteo")
    assert len(body["predictions"]) == 508


def test_out_of_range_is_422(forecast):
    assert client.get("/api/predictions", params=dict(ts="2030-01-01T09:00")).status_code == 422


def test_fetch_failure_is_503(monkeypatch):
    def boom():
        raise OSError("down")
    monkeypatch.setattr(weather, "fetch_forecast", boom)
    r = client.get("/api/predictions", params=dict(ts="2026-11-18T18:00"))
    assert r.status_code == 503 and r.json()["detail"] == "weather unavailable"


@pytest.mark.parametrize("bad", [dict(temp="nan"), dict(rain=-1), dict(humidity=900)])
def test_bad_weather_is_422(bad):
    q = dict(ts="2026-11-18T18:00", temp=8, rain=0, wind=3, humidity=50) | bad
    assert client.get("/api/predictions", params=q).status_code == 422


def test_fetch_failure_is_cached(monkeypatch):
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise OSError("down")
    monkeypatch.setattr(weather.httpx, "get", boom)
    monkeypatch.setattr(weather, "_cache", {"at": 0.0, "data": None, "failed_at": None})
    for _ in range(2):
        with pytest.raises(weather.WeatherUnavailable):
            weather.resolve_weather(datetime(2026, 11, 18, 18), {})
    assert calls == [1]
