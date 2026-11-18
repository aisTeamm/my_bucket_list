# 실시간 재고 · 재배치 추천 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 실시간 재고와 누적 예측으로 예상 재고를 계산하고, 부족·과잉 판정과 가까운 순 이동 추천을 API와 지도로 제공한다.

**Architecture:** `stock.py`(서울 API, 캐시) + `rebalance.py`(순수 함수: 누적·판정·매칭) + `main.py`에 `/api/rebalance`. 프론트는 모드 전환.

**Tech Stack:** 1단계와 동일 (FastAPI, httpx, React, react-leaflet)

**Spec:** `docs/superpowers/specs/2026-11-18-stock-rebalance-design.md`

## Global Constraints

- 키는 `os.environ["SEOUL_API_KEY"]`, 응답·예외 메시지·로그에 URL/키 금지
- 판정 상수: 부족 `max(docks*0.2, 2)`, 과잉 `docks*1.0`, 목표 `docks*0.5`, 최대 거리 3km
- 시각은 서울 naive datetime

## Review Focus

- 키 미설정 → 503 (Task 3 테스트)
- 같은 대여소가 부족이면서 과잉일 수 없음 (판정 배타, Task 2 테스트)
- 거치대 0 → 모델 n_docks 사용 (Task 2 테스트)
- 서울 API 오류 응답(`RESULT.CODE`가 INFO-000 아님) → 실패 처리 (Task 1 테스트)
- 이동이 없는 경우 `moves: []` (Task 2 테스트)

---

### Task 1: stock

**Files:** Create `backend/app/stock.py`, `backend/tests/test_stock.py`, `backend/.env.example`

**Interfaces:** Produces `parse_station_id(name: str) -> int | None`, `fetch_stock() -> dict[int, dict]` (`bikes, docks`), `get_stock() -> dict[int, dict]` (캐시, 실패 → `StockUnavailable`)

- [ ] 테스트: 이름 파싱, 페이지 넘김(1000개 → 다음 호출, 미만이면 멈춤), 오류 코드 → `StockUnavailable`, 키 없음 → `StockUnavailable`, 실패 캐시 → 두 번째는 호출 없음
- [ ] 실패 확인 → 구현 → 통과 → 커밋

### Task 2: rebalance

**Files:** Create `backend/app/rebalance.py`, `backend/tests/test_rebalance.py`

**Interfaces:** Produces `hour_weights(now: datetime, ts: datetime) -> list[tuple[datetime, float]]`, `status(expected: float, docks: int) -> str`, `plan_moves(rows: list[dict], max_km=3.0) -> list[dict]` (rows: `station_id, lat, lon, docks, expected, rent, status`)

- [ ] 테스트: 스펙 9장 판정 경계·매칭·누적, 배타성, 이동 없음 → `[]`
- [ ] 실패 확인 → 구현 → 통과 → 커밋

### Task 3: API + 수집

**Files:** Modify `backend/app/main.py`; Create `backend/collect_stock.py`, `backend/tests/test_rebalance_api.py`

**Interfaces:** Consumes Task 1 `get_stock`, Task 2 전부, 1단계 `Predictor.predict`, `weather.resolve_weather`

- [ ] 테스트: 정상 응답 키/개수, 재고 실패 → 503 `stock unavailable`, 응답 텍스트에 키 문자열 없음
- [ ] 실패 확인 → 구현 → 통과 → 실제 키로 1회 확인 → 커밋

### Task 4: frontend

**Files:** Modify `frontend/src/App.jsx`, `frontend/src/App.css`

- [ ] 모드 전환, 상태 색 핀, 팝업, 이동 선(Polyline), 이동 목록, 상태 요약, 503 안내
- [ ] `npm run build` → 프록시로 `/api/rebalance` 확인 → 커밋
