# 대여소 입지 추천 (증설 후보 · 신규 후보) 설계

> 브랜치 `feature/web`. 발표자료 10쪽 "대여소·주차구역 입지 추천", 기획안 방식 B(추가 데이터 + 가중치).
> 2026-11-20 결정: 두 부분 모두 구현, 추가 데이터 3종 모두 사용, 가중치는 기존 대여소 데이터로 회귀 추정(A안).

## 1. 범위

| 포함 | 제외 |
| --- | --- |
| 신규 후보: 500m 공백 격자 + 회귀 예측 수요 점수 | LightGBM 등 새 ML 모델 학습 (AI 팀원 영역) |
| 증설 후보: 기존 대여소 점수 (실제 이력 기반) | 실시간 재고 이력 사용 (3일치라 근거 약함) |
| `/api/sites`, "입지 추천" 탭 | 토지 용도·도로 폭 등 설치 가능 여부 판단 |
| 데이터 준비 스크립트 1회 실행 | 서버에서 외부 데이터 실시간 호출 |

`models/`(AI 팀원 산출물)는 읽기만 한다.

## 2. 데이터 준비 (`backend/build_sites.py`, 수동 1회 실행)

| 데이터 | 출처 | 사용 |
| --- | --- | --- |
| 지하철역 | 서울 API `subwayStationMaster` (`LAT`, `LOT`) | 좌표 |
| 버스정류장 | 서울 API `busStopLocationXyInfo` (`XCRD`=경도, `YCRD`=위도) | 좌표 |
| 생활인구 | 서울 API `SPOP_LOCAL_RESD_DONG` (`ADSTRD_CODE_SE`, `TOT_LVPOP_CO`) | 받을 수 있는 최근 7일, 행정동별 시간 평균 |
| 행정동 경계 | GitHub `vuski/admdongkor` GeoJSON (`adm_cd2` 앞 8자리 = `ADSTRD_CODE_SE`) | 3개 구 범위, 격자 → 행정동 |

- 키는 `SEOUL_API_KEY`(기존). URL 경로에 들어가므로 예외·출력에 URL을 남기지 않는다(`stock.py`와 같은 방식).
- 원본은 `data/raw/`(gitignore). 결과는 `backend/resources/sites.json`으로 커밋한다(`data/`는 gitignore라 쓰지 않음).
- 대상 구: 영등포구, 강서구, 마포구 (행정동 이름의 구 이름으로 거름).

## 3. 공통 특성 (점 하나 기준)

- `subway`: 반경 500m 안 지하철역 수 (같은 역 이름은 1개로 셈, 환승역 중복 제거)
- `bus`: 반경 500m 안 버스정류장 수
- `pop`: 점이 속한 행정동의 생활인구 ÷ 행정동 면적(km²)
- 거리는 haversine. 점-다각형 판정은 ray casting, 면적은 위경도를 m로 평면 근사한 신발끈 공식(직접 구현, 새 의존성 없음).
- `station_profile`에 없는 대여소 5곳은 회귀·증설 점수에서 빠지고, `nearest_m` 계산에는 508곳 모두 쓴다.

## 4. 신규 후보

1. 3개 구를 250m 격자로 나누고, 칸 중심이 3개 구 행정동 안에 있는 칸만 남긴다(약 1,400칸).
2. 칸마다 §3 특성과 `nearest_m`(가장 가까운 대여소 거리)을 계산한다.
3. 회귀: 기존 대여소(`station_profile`에 있는 곳)에 §3 특성을 붙이고
   `log1p(station_mean_rent × 24) ~ 1 + log1p(subway) + log1p(bus) + log1p(pop)` 을 numpy 최소제곱으로 푼다.
   5-겹 교차검증 R²도 계산한다. 계수와 R²는 결과 파일에 저장해 화면에 보여준다.
4. 후보 칸: `nearest_m > 500`. 예측 수요 `demand = expm1(예측)` (회/일).
   공급 부족도 `gap = min(nearest_m / 500, 2)`. 점수 `score = demand × gap`.
   접근성은 회귀식에 들어 있으므로 따로 곱하지 않는다.
5. 상위 10곳: 점수 순으로 고르되 이미 고른 곳과 500m 이상 떨어진 칸만.

## 5. 증설 후보

기존 대여소마다(`station_profile`, 일 단위 = 시간 평균 × 24):

- `am_out` = 일 대여 × `rent_am_ratio` − 일 반납 × `ret_am_ratio` (출근 시간 순유출)
- `pm_in` = 일 반납 × `ret_pm_ratio` − 일 대여 × `rent_pm_ratio` (퇴근 시간 반납 과잉)
- `per_dock` = 일 대여 ÷ `n_docks`

각각 0 미만은 0, 결측은 0으로 두고 최댓값으로 나눠 0~1로 맞춘 뒤 평균 → `score`. 상위 10곳.

## 6. 결과 파일과 API

`backend/resources/sites.json`:

```json
{"built": "2026-11-20", "radius_m": 500, "cell_m": 250,
 "model": {"coef": {"intercept": 0, "subway": 0, "bus": 0, "pop": 0}, "r2_cv": 0.0, "n": 503},
 "cells": [{"lat": 0, "lon": 0, "subway": 0, "bus": 0, "pop": 0, "nearest_m": 0, "demand": 0, "score": 0}],
 "new": [{"rank": 1, "...": "cells 항목과 같은 필드"}],
 "expand": [{"rank": 1, "station_id": 0, "am_out": 0, "pm_in": 0, "per_dock": 0, "score": 0}]}
```

- `cells`는 후보 칸(`nearest_m > 500`)만.
- `GET /api/sites`: 파일을 읽어 그대로 돌려준다(시작 시 1회 로드). 파일이 없으면 503 `"sites not built"`.

## 7. 화면 ("입지 추천" 탭)

- 지도: 후보 칸을 250m 사각형으로 점수에 따라 색(연한색 → 진한색). 신규 상위 10곳은 번호 마커.
  증설 상위 10곳은 대여소 위치에 다른 색 번호 마커.
- 사이드바: "신규 후보" / "증설 후보" 목록. 각 줄에 근거
  (신규: 지하철 n · 버스 n · 인구 밀도 · 예상 대여 n회/일 · 가장 가까운 대여소 n m,
  증설: 출근 순유출 n · 퇴근 반납 과잉 n · 거치대당 대여 n).
  상단에 회귀 결과(R², 계수 부호) 한 줄. 클릭하면 지도 이동.

## 8. 테스트 (외부 API 호출 없음)

- 반경 개수 세기(환승역 중복 제거 포함), 점-다각형 판정, 격자 생성
- 회귀: 알려진 계수로 만든 가짜 데이터에서 계수 복원
- 상위 10곳 500m 간격 조건, 증설 점수(결측·음수 처리)
- `/api/sites`: 파일 있음 → 200, 없음 → 503
