"""입지 추천 점수. 신규 후보는 회귀로 추정한 수요, 증설 후보는 실제 이용 이력으로 매긴다."""
import json
import math
from pathlib import Path

import numpy as np

from app.geo import dist_m

FEATURES = ("subway", "bus", "pop")
RESOURCES = Path(__file__).resolve().parent.parent / "resources"


def _design(X):
    X = np.log1p(np.asarray(X, dtype=float))
    return np.column_stack([np.ones(len(X)), X])


def fit(X, y, folds: int = 5) -> dict:
    """log1p(y) ~ 1 + log1p(X) 최소제곱. r2_cv는 5-겹 교차검증 예측으로 계산(로그 단위)."""
    A, t = _design(X), np.log1p(np.asarray(y, dtype=float))
    beta = np.linalg.lstsq(A, t, rcond=None)[0]
    pred = np.empty_like(t)
    idx = np.random.default_rng(0).permutation(len(t))
    for part in np.array_split(idx, folds):
        train = np.setdiff1d(idx, part)
        pred[part] = A[part] @ np.linalg.lstsq(A[train], t[train], rcond=None)[0]
    r2 = 1 - ((t - pred) ** 2).sum() / ((t - t.mean()) ** 2).sum()
    return {"coef": dict(zip(("intercept", *FEATURES), map(float, beta))), "r2_cv": float(r2), "n": len(t)}


def neighbor_demand(pts, st_pts, st_daily, lo: float = 500, hi: float = 1500) -> np.ndarray:
    """(lo, hi] 안 대여소의 log1p(하루 대여)를 1/d 가중 평균 → expm1. 범위 안에 없으면 0."""
    t = np.log1p(np.asarray(st_daily, dtype=float))
    ok = ~np.isnan(t)  # 대여량이 없는 대여소는 이웃에서 뺀다
    t = np.where(ok, t, 0)
    out = []
    for la, lo_ in pts:
        d = dist_m(la, lo_, st_pts[:, 0], st_pts[:, 1])
        w = np.where(ok & (d > lo) & (d <= hi), 1 / np.maximum(d, 1), 0)
        out.append(float(np.expm1(w @ t / w.sum())) if w.sum() > 0 else 0.0)
    return np.array(out)


def validate_neighbor(st_pts, st_daily, lo: float = 500, hi: float = 1500) -> float:
    """각 대여소를 (lo, hi] 이웃만으로 예측한 R²(로그 단위). lo 안 대여소는 숨긴 셈이라 공백 칸과 조건이 같다."""
    t = np.log1p(np.asarray(st_daily, dtype=float))
    p = np.log1p(neighbor_demand(st_pts, st_pts, st_daily, lo, hi))
    m = (p > 0) & ~np.isnan(t)  # 이웃이 없는 대여소는 후보 칸처럼 0이 되므로 검증에서 뺀다
    t, p = t[m], p[m]
    return float(1 - ((t - p) ** 2).sum() / ((t - t.mean()) ** 2).sum())


def unique_stations(rows, within_m: float = 500) -> np.ndarray:
    """(이름, lat, lon) → 좌표 배열. 이름이 같고 within_m 안이면 환승역으로 보고 1곳만 남긴다."""
    kept: list[tuple[str, float, float]] = []
    for name, la, lo in rows:
        if not any(n == name and dist_m(la, lo, a, b) <= within_m for n, a, b in kept):
            kept.append((name, la, lo))
    return np.array([(a, b) for _, a, b in kept])


def pick_top(rows: list[dict], n: int = 10, min_m: float = 500) -> list[dict]:
    top = []
    for r in sorted(rows, key=lambda r: -r["score"]):
        if all(dist_m(r["lat"], r["lon"], t["lat"], t["lon"]) >= min_m for t in top):
            top.append({**r, "rank": len(top) + 1})
            if len(top) == n:
                break
    return top


def _z(v) -> float:
    return 0.0 if v is None or math.isnan(v) else float(v)


def expand_scores(profile: list[dict], docks: dict[int, int]) -> list[dict]:
    """일 단위(시간 평균 × 24) 출근 순유출, 퇴근 반납 과잉, 거치대당 대여 → 각 최댓값으로 나눠 평균."""
    rows = []
    for p in profile:
        rent, ret = 24 * _z(p["station_mean_rent"]), 24 * _z(p["station_mean_ret"])
        d = docks.get(p["station_id"]) or 0
        rows.append(dict(station_id=p["station_id"],
                         am_out=round(max(0.0, rent * _z(p["rent_am_ratio"]) - ret * _z(p["ret_am_ratio"])), 1),
                         pm_in=round(max(0.0, ret * _z(p["ret_pm_ratio"]) - rent * _z(p["rent_pm_ratio"])), 1),
                         per_dock=round(rent / d, 2) if d > 0 else 0.0))
    top = {k: max((r[k] for r in rows), default=0) or 1 for k in ("am_out", "pm_in", "per_dock")}
    for r in rows:
        r["score"] = round(sum(r[k] / top[k] for k in top) / 3, 3)
    return sorted(rows, key=lambda r: -r["score"])


def load(path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
