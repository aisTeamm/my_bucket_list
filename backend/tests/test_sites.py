import json
import math

import numpy as np

from app.geo import M_PER_DEG
from app.sites import expand_scores, fit, load, neighbor_demand, pick_top


def test_fit_recovers_coefficients():
    rng = np.random.default_rng(1)
    X = rng.integers(0, 30, size=(200, 3)).astype(float)
    y = np.expm1(1 + np.log1p(X) @ np.array([0.5, 0.3, 0.2]))
    m = fit(X, y)
    assert m["n"] == 200 and m["r2_cv"] > 0.99
    for k, v in dict(intercept=1, subway=0.5, bus=0.3, pop=0.2).items():
        assert abs(m["coef"][k] - v) < 1e-6


def test_neighbor_demand():
    st = np.array([[37.5 + m / M_PER_DEG, 126.9] for m in (300, 600, 1200)])
    out = neighbor_demand(np.array([[37.5, 126.9], [37.6, 126.9]]), st, [1000, 9, 99])
    w = np.array([1 / 600, 1 / 1200])
    assert abs(out[0] - np.expm1(w @ np.log1p([9, 99]) / w.sum())) < 1e-6  # 300m 대여소는 무시
    assert out[1] == 0  # 범위 안에 대여소 없음


def test_pick_top_keeps_distance():
    rows = [dict(lat=37.5, lon=126.9, score=9), dict(lat=37.501, lon=126.9, score=8),  # 111m 떨어짐
            dict(lat=37.51, lon=126.9, score=5)]
    top = pick_top(rows, n=10, min_m=500)
    assert [(r["rank"], r["score"]) for r in top] == [(1, 9), (2, 5)]


def test_expand_scores_handles_nan_zero_and_negative():
    prof = [
        dict(station_id=1, station_mean_rent=4.0, station_mean_ret=1.0, rent_am_ratio=0.3, ret_am_ratio=0.05,
             rent_pm_ratio=0.1, ret_pm_ratio=0.3),
        dict(station_id=2, station_mean_rent=1.0, station_mean_ret=3.0, rent_am_ratio=math.nan, ret_am_ratio=0.3,
             rent_pm_ratio=math.nan, ret_pm_ratio=0.2),
        dict(station_id=3, station_mean_rent=2.0, station_mean_ret=2.0, rent_am_ratio=0.1, ret_am_ratio=0.1,
             rent_pm_ratio=0.1, ret_pm_ratio=0.1),
    ]
    out = expand_scores(prof, {1: 10, 2: 10, 3: 0})
    by = {r["station_id"]: r for r in out}
    assert out[0]["station_id"] == 1
    assert by[1]["am_out"] == round(96 * 0.3 - 24 * 0.05, 1)
    assert by[2]["am_out"] == 0 and by[3]["per_dock"] == 0  # 음수 → 0, 거치대 0 → 0
    assert by[2]["pm_in"] > 0 and all(0 <= r["score"] <= 1 for r in out)


def test_load(tmp_path):
    assert load(tmp_path / "none.json") is None
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"new": []}))
    assert load(p) == {"new": []}


def test_unique_stations_by_name_and_distance():
    from app.sites import unique_stations
    rows = [("양평", 37.49, 127.49), ("양평", 37.5256, 126.8861),  # 같은 이름, 53km 떨어진 다른 역
            ("신촌", 37.555, 126.937), ("신촌", 37.5598, 126.9426),  # 715m: 서로 다른 역
            ("합정", 37.549, 126.914), ("합정", 37.5492, 126.9142)]  # 환승역: 같은 역
    assert len(unique_stations(rows, within_m=500)) == 5


def test_neighbor_demand_ignores_nan_station():
    st = np.array([[37.5 + m / M_PER_DEG, 126.9] for m in (600, 1200)])
    out = neighbor_demand(np.array([[37.5, 126.9]]), st, [math.nan, 99])
    assert abs(out[0] - 99) < 1e-6


def test_validate_skips_stations_without_neighbors():
    from app.sites import validate_neighbor
    # 0~2번은 서로 이웃, 3번은 10km 밖 외톨이: 외톨이는 평균으로 채워 넣지 않고 R²에서 뺀다
    st = np.array([[37.5 + m / M_PER_DEG, 126.9] for m in (0, 800, 1600, 10000)])
    assert validate_neighbor(st, [10, 30, 20, 1000]) == validate_neighbor(st[:3], [10, 30, 20])
