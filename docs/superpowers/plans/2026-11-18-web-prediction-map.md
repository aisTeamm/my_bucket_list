# 수요 예측 API + 지도 웹 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 서비스 모델(S1)로 시각별 대여소 대여·반납 예측을 제공하는 FastAPI와 이를 지도에 그리는 React 앱.

**Architecture:** FastAPI가 시작 시 모델·대여소 데이터를 메모리에 올리고, 요청마다 508행 feature를 만들어 한 번에 예측한다. 날씨는 Open-Meteo(1시간 캐시) 또는 쿼리 입력. 프론트는 Vite dev proxy로 `/api`를 호출한다.

**Tech Stack:** Python 3.12+, FastAPI, LightGBM 4.x, polars, holidays, httpx, pytest / Vite, React, react-leaflet

**Spec:** `docs/superpowers/specs/2026-11-18-web-prediction-map-design.md`

## Global Constraints

- feature 순서 = `models/feature_spec.json`의 `feature_sets.S1`, 값은 float32
- 모델 로드는 `lgb.Booster(model_str=...)` (문자열)
- 시각은 서울 시간 naive datetime, 정각으로 버림
- `dow`: 월=0…일=6, `is_weekend`: dow>=5, 공휴일은 `holidays.KR`
- Open-Meteo 좌표 37.5714, 126.9658, `timezone=Asia/Seoul`, `wind_speed_unit=ms`

## Review Focus

- 공휴일이 금요일/월요일일 때 `before_holiday`/`after_holiday` → 학습 코드 규칙대로 (Task 1 테스트)
- 48시간 밖 시각 + 날씨 미입력 → 422, 네트워크 실패 → 503 (Task 2 테스트)
- 날씨 일부만 입력 → 나머지는 예보로 채움 (Task 2 테스트)
- `ts`에 분이 있음 (`18:30`) → 18:00으로 버림 (Task 2 테스트)
- 프로필에 없는 대여소 → NaN 그대로 (LightGBM 결측 처리), 행은 빠지지 않음 (Task 1 테스트: 508행)

---

### Task 1: predictor

**Files:** Create `backend/requirements.txt`, `backend/app/__init__.py`, `backend/app/predictor.py`, `backend/tests/test_predictor.py`

**Interfaces:**
- Produces: `Predictor()` (모델 경로 기본 = 레포 `models/`), `Predictor.stations() -> list[dict]` (`station_id, gu, lat, lon, n_docks`), `Predictor.predict(ts: datetime, weather: dict) -> list[dict]` (`station_id, rent, ret, net_out`), `calendar_features(ts: datetime) -> dict`

- [ ] 테스트: `test_shape_and_nonneg` (508행, rent/ret >= 0), `test_rain_lowers_rent` (2026-05-13 08:00, rain 5 vs 0 합계 비교), `test_calendar` (2026-05-13 수 8시 → dow=2, is_offday=0; 2026-12-25 → is_holiday=1, is_offday=1; 2026-12-24(목) → before_holiday=1; 2026-12-28(월) → after_holiday=1)
- [ ] 실패 확인 → 구현 → `cd backend && pytest -q` 통과 → 커밋

### Task 2: weather + API

**Files:** Create `backend/app/weather.py`, `backend/app/main.py`, `backend/tests/test_api.py`

**Interfaces:**
- Consumes: Task 1 `Predictor`
- Produces: `fetch_forecast() -> dict[datetime, dict]` (캐시 1시간), `resolve_weather(ts, overrides: dict) -> dict` (`temp, rain, wind, humidity, source`; 범위 밖 & 미입력 → `WeatherOutOfRange`, 네트워크 실패 → `WeatherUnavailable`), `GET /api/stations`, `GET /api/predictions`

- [ ] 테스트 (TestClient, `fetch_forecast`를 monkeypatch): 4개 모두 입력 시 source=`manual`·호출 없음; 일부 입력 시 나머지는 예보; `ts=…18:30` → 응답 ts `…18:00:00`; 예보에 없는 시각 → 422; fetch 예외 → 503; `/api/stations` 508개
- [ ] 실패 확인 → 구현 → 통과 → 커밋

### Task 3: frontend

**Files:** Create `frontend/` (Vite React), `frontend/src/App.jsx`, `frontend/src/App.css`, `frontend/vite.config.js` (proxy `/api` → `http://localhost:8000`)

- [ ] 상단 바(시각 select: 다음 정각부터 48개, 날씨 표시, 직접 입력 토글 + 4개 입력), 지도(CircleMarker, 색 = net_out 발산 스케일 빨강/파랑, 반지름 = rent), 팝업, 순유출 상위 10 목록(클릭 시 flyTo), 503/422 시 직접 입력 열고 안내
- [ ] `npm run build` 성공, 백엔드와 함께 띄워 브라우저에서 확인 → 커밋
- [ ] README에 실행 방법 추가
