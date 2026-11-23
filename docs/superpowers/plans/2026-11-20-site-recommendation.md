# 대여소 입지 추천 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> 2026-11-20 변경: 예측 수요 = 주변 대여소 수요(스펙 §4.3). 회귀는 비교용 R²만.

**Goal:** 증설 후보(기존 대여소)와 신규 후보(500m 공백 격자)를 점수로 추천하는 `/api/sites`와 "입지 추천" 탭.

**Architecture:** 1회 실행 스크립트가 서울 API 3종 + 행정동 경계로 특성을 만들고 회귀로 가중치를 추정해 `backend/resources/sites.json`을 쓴다. 서버는 그 파일만 읽어 돌려주고, 프론트는 기존 지도 위에 격자와 번호 마커를 그린다.

**Tech Stack:** Python(numpy, polars, httpx — 모두 설치됨), FastAPI, React + react-leaflet.

**Spec:** `docs/superpowers/specs/2026-11-20-site-recommendation-design.md`

## Global Constraints

- 새 의존성 없음. 점-다각형·면적·회귀는 numpy/표준 라이브러리로.
- `SEOUL_API_KEY`는 URL 경로에 들어간다: 예외·출력·결과 파일에 URL/키를 남기지 않는다.
- `models/`는 읽기만. 원본은 `data/raw/`(gitignore), 결과는 `backend/resources/sites.json`(커밋).
- 반경 500m, 격자 250m, 상위 10곳, 상위끼리 간격 ≥ 500m, `gap = min(nearest_m/500, 2)`.
- 대상 구: 영등포구, 강서구, 마포구. 행정동 매칭: `adm_cd2[:8] == ADSTRD_CODE_SE`.
- 경계 출처 표기(CC BY 4.0, SGIS 공공누리 1유형)를 결과 파일 `source`와 지도 attribution에 넣는다.

## Review Focus

- 행정동이 MultiPolygon이고 구멍(inner ring)이 있을 수 있음 → 구멍 안 점은 밖으로 판정.
- 환승역(같은 `BLDN_NM`, 다른 노선) → 1개로 셈.
- `station_profile`의 비율 NaN, 거치대 0 → 증설 점수에서 0으로 처리, 0으로 나누기 없음.
- 후보 칸이 10개 미만이거나 모두 500m 안에 몰린 경우 → 있는 만큼만 반환.
- 결과 파일 없음 → `/api/sites` 503, 화면은 오류 문구.

---

### Task 1: 지리 계산 (`backend/app/geo.py`)

**Files:** Create `backend/app/geo.py`, Test `backend/tests/test_geo.py`

**Interfaces — Produces:**
- `dist_m(lat1, lon1, lat2, lon2)` → numpy 브로드캐스팅되는 haversine(m)
- `count_within(pts: np.ndarray[n,2], others: np.ndarray[m,2], r: float) -> np.ndarray[n] int`
- `nearest_m(pts, others) -> np.ndarray[n]`
- `in_multipolygon(lat, lon, mp: list) -> bool` (GeoJSON MultiPolygon 좌표, [lon, lat] 순서; 첫 링 바깥, 나머지 링 구멍)
- `area_km2(mp) -> float` (위경도 → m 평면 근사 신발끈, 바깥 − 구멍)
- `grid(lat0, lat1, lon0, lon1, cell_m) -> np.ndarray[k,2]` 칸 중심

- [ ] 테스트: 0.001° 위도 ≈ 111m; `count_within` 반경 경계; 정사각형+구멍 판정(구멍 안 False); 1km×1km 정사각형 면적 ≈ 1.0(±2%); `grid` 칸 간격 ≈ 250m.
- [ ] FAIL 확인 → 구현 → `pytest tests/test_geo.py` PASS → 커밋.

### Task 2: 점수 계산 (`backend/app/sites.py`)

**Files:** Create `backend/app/sites.py`, Test `backend/tests/test_sites.py`

**Interfaces — Consumes:** Task 1. **Produces:**
- `FEATURES = ("subway", "bus", "pop")`
- `fit(X: np.ndarray[n,3], y: np.ndarray[n]) -> dict` → `{"coef": {"intercept", "subway", "bus", "pop"}, "r2_cv": float, "n": int}`; 입력은 `log1p` 전 원값, 내부에서 `log1p`. 5-겹 CV(고정 셔플 seed 0).
- `neighbor_demand(pts, st_pts, st_daily, lo=500, hi=1500) -> np.ndarray` (회/일; (lo, hi] 대여소의 log1p 1/d 가중 평균 → expm1, 없으면 0)
- `validate_neighbor(st_pts, st_daily, lo=500, hi=1500) -> float` R²(로그 단위, 각 대여소를 나머지로 예측)
- `pick_top(rows: list[dict], n=10, min_m=500) -> list[dict]` score 내림차순, 서로 `min_m` 이상, `rank` 1부터 부여
- `expand_scores(profile: list[dict], docks: dict[int,int]) -> list[dict]` 스펙 §5 (`am_out`, `pm_in`, `per_dock`, `score`), score 내림차순 전체
- `load(path) -> dict | None`

- [ ] 테스트: 계수 (1, 0.5, 0.3, 0.2)로 만든 무잡음 데이터 → 계수 복원(±1e-6), r2_cv > 0.99; `neighbor_demand`가 300m 대여소 무시·600/1200m 1/d 가중·범위 밖뿐이면 0; `pick_top`이 붙어 있는 2칸 중 1칸만, 결과가 n 미만이어도 OK; `expand_scores`에서 NaN 비율·`n_docks` 0 → 해당 항 0, 음수 → 0, 최고 대여소가 1등.
- [ ] FAIL → 구현 → PASS → 커밋.

### Task 3: 데이터 빌드 스크립트 (`backend/build_sites.py`)

**Files:** Create `backend/build_sites.py`, `backend/resources/sites.json`(생성물)

**Interfaces — Consumes:** Task 1, 2. **Produces:** 스펙 §6 형식의 `sites.json` + `"source"`(출처 문구) + `"pop_date"`.

- 서울 API 페이지 1000개씩(`stock.py`처럼 키는 경로, 실패 시 `from None`으로 끊음).
- 생활인구: 날짜 없이 1행 조회로 최신 `STDR_DE_ID` 확인 → 최근 7일 × 하루 전체 → 3개 구 동만 동별 평균.
- 원본 API 응답은 `data/raw/*.json`에 캐시(재실행 시 재사용).
- 대여소: `models/stations.parquet`, `models/station_profile.parquet`.
- 출력 요약(칸 수, 후보 수, R², 계수)만 출력. 키·URL 출력 금지.

- [ ] `cd backend && .venv/bin/python build_sites.py` → 파일 생성, 요약 확인(칸 ≈ 1,400, R² 출력). 결과를 눈으로 점검(상위 후보가 강·공항 위가 아닌지). 커밋.

### Task 4: API (`/api/sites`)

**Files:** Modify `backend/app/main.py`, Test `backend/tests/test_sites_api.py`

- `GET /api/sites` → `sites.load(RESOURCES/"sites.json")` 결과, None이면 503 `"sites not built"`. 시작 시 1회 로드(모듈 변수).
- [ ] 테스트: 파일 있음 200 + `new`/`expand`/`model` 키; monkeypatch로 None → 503. FAIL → 구현 → 전체 `pytest` PASS → 커밋.

### Task 5: 화면 ("입지 추천" 탭)

**Files:** Modify `frontend/src/App.jsx`, `frontend/src/App.css`

- 모드 `sites` 추가, `/api/sites` 1회 fetch.
- 지도: `cells` → `Rectangle`(중심 ± 125m), 점수 분위로 4단계 색. `new` → 번호 마커(초록), `expand` → 대여소 위치 번호 마커(주황). attribution에 경계 출처.
- 사이드바: 회귀 요약 한 줄(R², n) + "신규 후보"/"증설 후보" 목록, 근거 문구는 스펙 §7, 클릭 → `flyTo`.
- [ ] `npx vite build` 성공 + 브라우저 확인 → 커밋.
