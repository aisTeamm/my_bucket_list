from datetime import datetime

import pytest

from app import weather


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(weather, "_cache", {"at": 0.0, "data": None, "failed_at": None})
    monkeypatch.setenv("KMA_API_KEY", "KMASECRET")


def test_pcp_values():
    assert [weather.parse_pcp(v) for v in ("강수없음", "0", "1mm 미만", "2.5mm", "30.0~50.0mm", "50.0mm 이상")] \
        == [0.0, 0.0, 0.5, 2.5, 30.0, 50.0]


def test_kma_base_is_second_latest():
    # 17:44 → 최신 발표 17시(17:10 공개), 그 이전 14시를 써야 현재 시간대(17시)가 포함된다
    assert weather.kma_base(datetime(2026, 11, 18, 17, 44)) == ("20261118", "1400")
    # 02:05 → 02시 발표는 아직 공개 전, 최신은 전날 23시 → 그 이전 20시
    assert weather.kma_base(datetime(2026, 11, 18, 2, 5)) == ("20261117", "2000")
    assert weather.kma_base(datetime(2026, 11, 18, 2, 10)) == ("20261117", "2300")


def test_kma_rows():
    items = [dict(category=c, fcstDate="20261118", fcstTime="1800", fcstValue=v)
             for c, v in (("TMP", "7"), ("PCP", "1mm 미만"), ("WSD", "2.7"), ("REH", "55"), ("SKY", "1"))]
    items.append(dict(category="TMP", fcstDate="20261118", fcstTime="1900", fcstValue="6"))  # 다른 항목 없음 → 제외
    assert weather.kma_rows(items) == {datetime(2026, 11, 18, 18): dict(temp=7.0, rain=0.5, wind=2.7, humidity=55.0,
                                                                         source="kma")}


def test_kma_with_partial_override(monkeypatch):
    def down():
        raise OSError("down")
    monkeypatch.setattr(weather, "open_meteo", down)
    monkeypatch.setattr(weather, "kma", lambda: {datetime(2026, 11, 18, 18): dict(temp=7.0, rain=0.0, wind=2.0,
                                                                                    humidity=50.0, source="kma")})
    w = weather.resolve_weather(datetime(2026, 11, 18, 18), {"rain": 3})
    assert w == dict(temp=7.0, rain=3.0, wind=2.0, humidity=50.0, source="kma")


def test_both_down_no_key_leak(monkeypatch):
    def down():
        raise OSError("down")

    def kma_down():
        raise OSError("http://apis.data.go.kr/...?serviceKey=KMASECRET")
    monkeypatch.setattr(weather, "open_meteo", down)
    monkeypatch.setattr(weather, "kma", kma_down)
    with pytest.raises(weather.WeatherUnavailable) as e:
        weather.resolve_weather(datetime(2026, 11, 18, 18), {})
    assert e.value.__context__ is None and e.value.__cause__ is None and "KMASECRET" not in str(e.value)


def test_kma_is_default(monkeypatch):
    monkeypatch.setattr(weather, "kma", lambda: {datetime(2026, 11, 18, 18): dict(temp=7.0, rain=0.0, wind=2.0,
                                                                                    humidity=50.0, source="kma")})
    monkeypatch.setattr(weather, "open_meteo", lambda: {datetime(2026, 11, 18, 18): dict(
        temp=1.0, rain=0.0, wind=1.0, humidity=1.0, source="open-meteo")})
    assert weather.resolve_weather(datetime(2026, 11, 18, 18), {})["source"] == "kma"


def test_open_meteo_when_kma_down(monkeypatch):
    def down():
        raise KeyError("KMA_API_KEY")
    monkeypatch.setattr(weather, "kma", down)
    monkeypatch.setattr(weather, "open_meteo", lambda: {datetime(2026, 11, 18, 18): dict(
        temp=1.0, rain=0.0, wind=1.0, humidity=1.0, source="open-meteo")})
    assert weather.resolve_weather(datetime(2026, 11, 18, 18), {})["source"] == "open-meteo"
