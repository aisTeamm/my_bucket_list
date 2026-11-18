# 수요 예측 API + 지도 웹 (1차) 설계

> 브랜치 `feature/web`. AI 파트(`ai` 브랜치)의 서비스 모델을 FastAPI로 서빙하고 React + Leaflet 지도에 표시한다.

## 1. 범위

| 포함 | 제외 (다음 단계) |
| --- | --- |
| 대여소 목록 API, 시각별 대여·반납 예측 API | 실시간 재고, 예상 재고, 부족·과잉 판정 |
| Open-Meteo 예보 연동, 날씨 직접 입력 | 재배치 매칭·VRP 경로 |
| 지도 표시, 시각 선택, 순유출 상위 10 목록 | 일반 이용자 화면, 배포 |

완료 기준: 로컬에서 백엔드와 프론트를 띄워 시각을 고르면 508개 대여소의 예측이 지도에 색으로 표시된다.

> 대여소 수: 처음엔 26.6월 기준 493곳으로 적었으나, 모델 데이터(`models/stations.parquet`)는 5개 시점을 합친 508곳이다. 508곳 전체를 예측하고 프로필이 없는 5곳은 NaN으로 둔다. 실시간 재고와 연결되는 곳은 479곳(2026-11-18 기준).

## 2. 모델 사용

- 모델: `models/service_rent_model.txt`, `models/service_return_model.txt` (LightGBM poisson, feature 세트 `S1`)
- 불러오기: `lgb.Booster(model_str=Path(...).read_text(encoding="utf-8"))` (한글 경로 문제로 문자열 로드)
- 입력 순서: `models/feature_spec.json`의 `feature_sets.S1` 순서 그대로. 모든 값은 float32
- 대여소: `models/stations.parquet` (`station_id, lat, lon, n_docks, gu, station_idx, gu_code`)
- 대여소 성격: `models/station_profile.parquet`를 `station_id`로 결합

### 2-1. feature 계산 (학습 코드 `src/04_join_external.py`와 동일하게)

예측 시점 T(정각, 서울 시간, timezone 없는 datetime)의 행은 [T, T+1) 구간을 예측한다.

| feature | 계산 |
| --- | --- |
| `hour` | T.hour |
| `dow` | T.weekday() (월=0 … 일=6) |
| `month` | T.month |
| `is_weekend` | dow >= 5 |
| `is_holiday` | `holidays.KR`에 T.date() 포함 |
| `is_offday` | 주말 또는 공휴일 |
| `before_holiday` | 오늘이 휴무일이 아니고 내일이 휴무일 |
| `after_holiday` | 오늘이 휴무일이 아니고 어제가 휴무일 |
| `temp, rain, wind, humidity` | T 시각 날씨 (아래) |
| `is_rain` | rain > 0 |

## 3. 날씨

- 기본: Open-Meteo forecast API, 서울(37.5714, 126.9658, ASOS 108 위치), `timezone=Asia/Seoul`, `wind_speed_unit=ms`, hourly `temperature_2m, precipitation, wind_speed_10m, relative_humidity_2m`
- 응답은 1시간 동안 메모리 캐시
- 쿼리 파라미터로 `temp, rain, wind, humidity` 중 일부를 주면 그 값으로 덮어씀. 네 값을 모두 주면 Open-Meteo를 호출하지 않음
- 기상청 단기예보 키를 받으면 `weather.py`의 조회 함수만 교체

> 변경(2026-11-18): 기상청 단기예보(`KMA_API_KEY`, 격자 60,127)가 기본, 실패하거나 키가 없으면 Open-Meteo. 학교망에서 Open-Meteo가 자주 끊겨서 바꿈. 현재 시간대를 포함하려고 공개된 최신 발표의 바로 이전 발표를 쓴다.

## 4. API

`GET /api/stations`
```json
[{"station_id": 207, "gu": "영등포구", "lat": 37.52, "lon": 126.89, "n_docks": 15}]
```

`GET /api/predictions?ts=2026-11-18T18:00&temp=&rain=&wind=&humidity=`
- `ts` 생략 시 다음 정각. 분·초는 버림. Open-Meteo 범위(지금~48시간) 밖이면 날씨 4개를 모두 줘야 함
```json
{
  "ts": "2026-11-18T18:00:00",
  "weather": {"temp": 8.1, "rain": 0.0, "wind": 2.3, "humidity": 55, "source": "open-meteo"},
  "predictions": [{"station_id": 207, "rent": 3.2, "ret": 1.1, "net_out": 2.1}]
}
```

오류: 날씨를 가져오지 못하면 503 `{"detail": "weather unavailable"}`, 범위 밖 시각에 날씨 미입력이면 422.

## 5. 프론트엔드

Vite + React + react-leaflet, OpenStreetMap 타일.

- 상단 바: 시각 선택(지금~48시간, 1시간 단위), 현재 날씨 표시, 날씨 직접 입력 토글
- 지도: 대여소마다 원. 색 = 순유출(빨강 = 유출 많음/부족 우려, 파랑 = 유입 많음), 크기 = 예측 대여량
- 팝업: 대여소번호, 구, 거치대 수, 예측 대여·반납·순유출
- 사이드 목록: 순유출 상위 10곳, 클릭하면 지도 이동
- 503 응답 시 날씨 직접 입력 칸을 열고 안내 문구 표시
- 개발 서버는 Vite proxy로 `/api` → `localhost:8000`

## 6. 파일 구성

```
backend/
  requirements.txt     fastapi, uvicorn, lightgbm, polars, pyarrow, numpy, holidays, httpx, pytest
  app/main.py          API 2개, CORS 불필요(프록시)
  app/predictor.py     모델·데이터 로드, feature 계산, 예측
  app/weather.py       Open-Meteo 조회 + 캐시
  tests/test_predictor.py
frontend/              Vite React 앱
```

## 7. 테스트

`tests/test_predictor.py` (네트워크 없이 날씨 직접 지정):
- 508행, 모든 예측값 >= 0
- 같은 시각에서 rain=5일 때 전체 예측 대여량 합이 rain=0일 때보다 작음
- 평일 8시 feature: `is_offday=0`, `dow`가 맞음. 공휴일(예: 2026-12-25)은 `is_holiday=1`

프론트는 브라우저로 직접 확인한다.

## 8. 위험

- Python 3.14에서 lightgbm 설치가 안 되면 `backend/.venv`를 Python 3.12로 만든다.
- 모델 학습 범위(2024.01–2026.03)를 벗어난 미래 시점은 대여소 성격이 변했을 수 있다. 1차에서는 그대로 사용한다.
