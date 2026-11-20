"""입지 추천 데이터 만들기 (수동 1회 실행): cd backend && .venv/bin/python build_sites.py

서울 API(지하철역·버스정류장·생활인구) + 행정동 경계(data/raw, vuski/admdongkor) → resources/sites.json.
SEOUL_API_KEY는 URL 경로에 들어가므로 예외·출력에 URL을 남기지 않는다.
"""
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import numpy as np
import polars as pl

from app import geo, sites

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
BOUNDARY = RAW / "HangJeongDong_ver20261001.geojson"
GU = ("영등포구", "강서구", "마포구")
RADIUS, CELL, TOP = 500, 250, 10
SOURCE = ("행정동 경계: 통계청 SGIS(공공누리 제1유형) 가공 vuski/admdongkor, CC BY 4.0 · "
          "지하철역·버스정류장·생활인구: 서울 열린데이터광장")


def _key() -> str:
    k = os.environ.get("SEOUL_API_KEY", "").strip()
    if not k:
        for line in (Path(__file__).parent / ".env").read_text().splitlines():
            if line.startswith("SEOUL_API_KEY="):
                k = line.split("=", 1)[1].strip()
    return k


def seoul(svc: str, arg: str = "", first_only: bool = False) -> list[dict]:
    """전체 행을 1000개씩 받아 data/raw에 캐시. first_only면 첫 행만(캐시 안 함)."""
    cache = RAW / f"{svc}{'_' + arg if arg else ''}.json"
    if not first_only and cache.exists():
        return json.loads(cache.read_text())
    key, rows, start, page = _key(), [], 1, 1 if first_only else 1000
    while True:
        try:
            body = httpx.get(f"http://openapi.seoul.go.kr:8088/{key}/json/{svc}/{start}/{start + page - 1}/{arg}",
                             timeout=30).raise_for_status().json()[svc]
        except Exception:
            body = None
        if body is None:  # 원래 예외(키가 든 URL)를 붙이지 않으려고 except 밖에서 올린다
            raise SystemExit(f"{svc} {arg} 받기 실패")
        rows += body["row"]
        if first_only:
            return rows
        if start + page > body["list_total_count"]:
            break
        start += page
    cache.write_text(json.dumps(rows, ensure_ascii=False))
    return rows


def load_dongs() -> list[dict]:
    g = json.loads(BOUNDARY.read_text())
    out = []
    for f in g["features"]:
        p = f["properties"]
        if p["sidonm"] == "서울특별시" and p["sggnm"] in GU:
            mp = f["geometry"]["coordinates"]
            pts = np.array([c[:2] for poly in mp for c in poly[0]])
            out.append(dict(code=p["adm_cd2"][:8], name=p["adm_nm"], mp=mp, area=geo.area_km2(mp),
                            box=(pts[:, 1].min(), pts[:, 1].max(), pts[:, 0].min(), pts[:, 0].max())))
    return out


def dong_of(lat, lon, dongs):
    for d in dongs:
        b = d["box"]
        if b[0] <= lat <= b[1] and b[2] <= lon <= b[3] and geo.in_multipolygon(lat, lon, d["mp"]):
            return d
    return None


def population(dongs) -> tuple[dict[str, float], str]:
    end = datetime.strptime(seoul("SPOP_LOCAL_RESD_DONG", first_only=True)[0]["STDR_DE_ID"], "%Y%m%d").date()
    days = [(end - timedelta(days=i)).strftime("%Y%m%d") for i in range(7)]
    codes = {d["code"] for d in dongs}
    total: dict[str, list[float]] = {c: [] for c in codes}
    for day in days:
        for r in seoul("SPOP_LOCAL_RESD_DONG", day):
            if r["ADSTRD_CODE_SE"] in codes:
                total[r["ADSTRD_CODE_SE"]].append(float(r["TOT_LVPOP_CO"]))
    return {c: (sum(v) / len(v) if v else 0.0) for c, v in total.items()}, f"{days[-1]}~{days[0]}"


def main():
    dongs = load_dongs()
    pop, pop_date = population(dongs)
    density = {d["code"]: pop[d["code"]] / d["area"] for d in dongs}

    subway = {}
    for r in seoul("subwayStationMaster"):
        subway.setdefault(r["BLDN_NM"], (float(r["LAT"]), float(r["LOT"])))  # 환승역은 이름 기준 1곳
    subway = np.array(list(subway.values()))
    bus = np.array([(float(r["YCRD"]), float(r["XCRD"])) for r in seoul("busStopLocationXyInfo")
                    if r["YCRD"] and r["XCRD"]])

    def features(pts):
        dens = [density[d["code"]] if (d := dong_of(la, lo, dongs)) else None for la, lo in pts]
        return geo.count_within(pts, subway, RADIUS), geo.count_within(pts, bus, RADIUS), dens

    st = pl.read_parquet(ROOT / "models" / "stations.parquet")
    prof = pl.read_parquet(ROOT / "models" / "station_profile.parquet")
    st_pts = st.select("lat", "lon").to_numpy()

    # 예측 수요 = 주변 대여소 수요. 추가 데이터 회귀는 비교용 R²만(스펙 §4.3)
    rent = dict(zip(prof["station_id"], prof["station_mean_rent"]))
    has = [sid in rent for sid in st["station_id"]]
    dem_pts = st_pts[has]
    dem = np.array([rent[sid] * 24 for sid in st["station_id"] if sid in rent])
    sub_n, bus_n, dens = features(dem_pts)
    ok = [p is not None for p in dens]
    feat = sites.fit(np.column_stack([sub_n, bus_n, [p or 0 for p in dens]])[ok], dem[ok])
    model = dict(method="주변 대여소 수요 (500~1500m, 거리 역가중)", r2=sites.validate_neighbor(dem_pts, dem),
                 n=len(dem), features=feat)

    # 신규 후보: 3개 구 격자 중 가장 가까운 대여소가 500m보다 먼 칸
    boxes = np.array([d["box"] for d in dongs])
    cells = geo.grid(boxes[:, 0].min(), boxes[:, 1].max(), boxes[:, 2].min(), boxes[:, 3].max(), CELL)
    cells = np.array([c for c in cells if dong_of(c[0], c[1], dongs)])
    near = geo.nearest_m(cells, st_pts)
    cand = cells[near > RADIUS]
    near = near[near > RADIUS]
    sub_n, bus_n, dens = features(cand)
    # 설치 가능 여부: 기존 대여소 95%가 만족하는 반경 500m 버스정류장 수 이상(한강·공원·공항 부지 제외)
    min_bus = int(np.percentile(geo.count_within(st_pts, bus, RADIUS), 5))
    keep = bus_n >= min_bus
    cand, near, sub_n, bus_n = cand[keep], near[keep], sub_n[keep], bus_n[keep]
    dens = [p for p, k in zip(dens, keep) if k]
    demand = sites.neighbor_demand(cand, dem_pts, dem)
    rows = [dict(lat=round(float(la), 6), lon=round(float(lo), 6), subway=int(s), bus=int(b), pop=round(p) if p is not None else None,
                 nearest_m=round(float(n)), demand=round(float(dm), 1),
                 score=round(float(dm) * min(float(n) / RADIUS, 2), 1))
            for (la, lo), s, b, p, n, dm in zip(cand, sub_n, bus_n, dens, near, demand)]

    # 증설 후보
    docks = dict(zip(st["station_id"], st["n_docks"]))
    loc = {sid: (la, lo) for sid, la, lo in zip(st["station_id"], st["lat"], st["lon"])}
    expand = [{**r, "rank": i + 1, "lat": loc[r["station_id"]][0], "lon": loc[r["station_id"]][1]}
              for i, r in enumerate(sites.expand_scores(prof.to_dicts(), docks)[:TOP])]

    out = dict(built=date.today().isoformat(), radius_m=RADIUS, cell_m=CELL, min_bus=min_bus, pop_date=pop_date, source=SOURCE,
               model=model, cells=rows, new=sites.pick_top(rows, TOP, RADIUS), expand=expand)
    sites.RESOURCES.mkdir(exist_ok=True)
    (sites.RESOURCES / "sites.json").write_text(json.dumps(out, ensure_ascii=False))
    print(f"격자 {len(cells)}칸, 후보 {len(rows)}칸(버스정류장 {min_bus}곳 이상), 주변 수요 R²={model['r2']:.3f} (n={model['n']}),",
          f"추가 데이터 회귀 R²(CV)={feat['r2_cv']:.3f}, 생활인구 {pop_date}")


if __name__ == "__main__":
    main()
