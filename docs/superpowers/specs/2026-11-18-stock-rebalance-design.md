# 실시간 재고 · 부족/과잉 판정 · 재배치 이동 추천 (2단계) 설계

> 브랜치 `feature/web`. 1단계(예측 API + 지도) 위에 올린다. 기획안 5장.

## 1. 범위

| 포함 | 제외 |
| --- | --- |
| 서울 `bikeList` 실시간 재고, 예상 재고, 부족·과잉 판정 | 트럭 순회 경로(VRP), 최소비용 흐름 |
| 가까운 순 탐욕 매칭 이동 추천, 지도 선·목록 | 재고 이력으로 모델 재학습 |
| 재고 이력 수집 스크립트 (10분 cron) | |

## 2. 인증키

- `backend/.env`의 `SEOUL_API_KEY`. `uvicorn --env-file .env`로 환경변수에 올리고 `os.environ`으로 읽는다.
- `.env`는 `.gitignore` 대상. `backend/.env.example`만 커밋한다.
- 키는 URL 경로에 들어가므로 예외 메시지·로그·API 응답에 URL을 넣지 않는다. 실패 시 응답은 `"stock unavailable"`만.
- 서울 API는 http만 제공한다(평문 전송). 서버에서만 호출하고 프론트에는 키를 절대 보내지 않는다.

## 3. 실시간 재고 (`app/stock.py`)

- `http://openapi.seoul.go.kr:8088/{KEY}/json/bikeList/{start}/{end}/`, 1000개씩 받다가 1000개 미만이면 멈춘다.
- `stationName`의 `"102. 망원역…"` 앞 숫자 → `station_id`. 숫자로 시작하지 않으면 버린다.
- 사용 필드: `parkingBikeTotCnt` → `bikes`, `rackTotCnt` → `docks`. 같은 번호가 여러 번 나오면 마지막 값.
- 60초 캐시. 실패는 60초간 캐시(날씨와 같은 방식).

## 4. 예상 재고와 판정 (`app/rebalance.py`)

지금 시각 `now`, 선택 시각 `ts`(구간 [ts, ts+1h)).

- 누적 예측: 현재 시간대 `H0 = floor(now)`는 남은 비율 `(H0+1h − now)/1h`만큼, `H0+1h … ts`는 전부 더한다. `ts < H0+1h`이면 `ts = H0+1h`로 본다.
- `expected = bikes − Σrent + Σret`
- 거치대 `docks`는 실시간 값, 없거나 0이면 모델의 `n_docks`.
- 판정 (상수 한 곳):
  - 부족: `expected < max(docks × 0.2, 2)`
  - 과잉: `expected > docks × 1.5` (실제로 거치대보다 많은 경우가 흔해 1.0에서 상향, 2026-11-18)
  - 정상: 그 외 / 실시간 재고 없음: `unknown`

## 5. 이동 추천

- 목표 재고 `target = docks × 0.5`
- 부족 대여소 필요량 `need = ceil(target − expected)`, 과잉 대여소 여유량 `give = floor(expected − docks)` (거치대 수까지 빼 감, ≥ 1인 것만)
- 우선순위 `priority = need × Σrent` 내림차순으로 부족 대여소를 돈다.
- 각 부족 대여소는 3km 이내 과잉 대여소를 가까운 순(하버사인)으로 보며 `min(need, 남은 give)`만큼 배정한다.
- 출력 `moves`: `{from_id, to_id, bikes, distance_km, priority}` (우선순위 순)

## 6. API

`GET /api/rebalance?ts=…&temp=&rain=&wind=&humidity=` (날씨 규칙은 `/api/predictions`와 같음)

```json
{
  "ts": "2026-11-18T18:00:00", "now": "2026-11-18T16:20:00", "weather": {...},
  "stations": [{"station_id": 102, "bikes": 15, "docks": 15, "rent": 3.1, "ret": 2.0,
                "expected": 13.9, "status": "normal"}],
  "moves": [{"from_id": 103, "to_id": 207, "bikes": 4, "distance_km": 1.2, "priority": 31.0}]
}
```

- 재고 실패/키 없음 → 503 `stock unavailable`. 날씨 오류는 기존과 같음(503/422).

## 7. 재고 이력 수집 (`backend/collect_stock.py`)

- 실행 시 서울 전체 재고를 `data/stock/YYYY-MM-DD.csv`(레포 루트 `data/`, gitignore)에 `ts, station_id, bikes, docks`로 덧붙인다.
- cron 예: `*/10 * * * * cd …/backend && .venv/bin/python collect_stock.py`

## 8. 화면

- 상단 `예측 / 재배치` 전환. 재배치 모드:
  - 핀 색 = 상태 (빨강 부족, 파랑 과잉, 회색 정상, 연회색 정보 없음)
  - 팝업: 현재 재고/거치대, 예측 대여·반납, 예상 재고, 상태
  - 이동 추천: 지도에 보내는 곳→받는 곳 선, 사이드 목록(우선순위 순, 클릭 시 두 지점이 보이게 이동)
  - 상태별 개수 요약
- 503 `stock unavailable`이면 안내 문구와 함께 예측 모드 유지

## 9. 테스트

- 이름 파싱: `"102. 망원역"` → 102, `"테스트"` → 버림
- 판정 경계: docks 10 → expected 1.9 부족, 2.0 정상, 10.0 정상, 10.1 과잉
- 매칭: give 초과 배정 없음, 3km 밖 무시, 우선순위 높은 곳이 먼저 가져감, 필요량 초과 배정 없음
- 누적: 남은 비율 반영 (now=16:30, ts=17:00 → 16시 예측×0.5 + 17시 예측)
- API: `stock`·`fetch_forecast` monkeypatch, 503, 응답 키 확인, 키가 응답에 안 섞임
