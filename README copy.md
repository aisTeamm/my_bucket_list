# 따릉이 수요예측 프로젝트

## 폴더 구성

```
docs/                    기획안, 모델 개발안
data/raw/weather/        ASOS 서울(108) 시간자료 2024.01-2026.11
data/raw/stations/       대여소 정보 5개 시점(24.6 ~ 26.6월 기준)
data/raw/holidays/       공휴일 2024-2026
data/raw/monthly/        대여소별 월별 이용정보 2026.01-06
data/raw/rentals/        대여이력 (아래 스크립트로 받음)
download_rentals.py      대여이력 내려받기 스크립트
```

## 시작 순서

1. Python 3.10 이상을 설치한다.
2. 이 폴더에서 대여이력을 받는다. 약 4.5GB이며 이미 받은 파일은 건너뛴다.

   ```
   python download_rentals.py
   ```

3. 2024·2025년 ZIP은 압축을 풀지 않고 코드에서 바로 읽어도 된다. 풀면 약 15GB가 더 필요하다.

## 학습 파이프라인 실행

가상환경: `C:\Users\a8534\.venvs\ddareungi` (Python 3.12, OneDrive 동기화를 피하려고 프로젝트 밖에 둠)

```
cd src
python 01_load_rentals.py    # 대여이력 → data/interim/rentals/*.parquet (정제 통계: reports/cleaning_stats.csv)
python 02_station_master.py  # 대여소 5개 시점 → data/interim/stations.parquet
python 03_aggregate.py       # 대여소×시간 대여·반납 집계 → data/interim/station_hour.parquet
python check_monthly.py      # 공식 월별 통계와 비교 → reports/check_monthly.csv
python 04_join_external.py   # 날씨·달력 → data/interim/hourly_context.parquet
python 05_features.py        # feature 표 → data/processed/features.parquet
python 06_train.py           # 실험·최종 학습 → models/, reports/experiments.csv, reports/test_metrics.csv
python 07_evaluate.py        # 구간별 분석, Precision@20, 그래프 → reports/
```

날씨 파일을 새로 받으면 04 → 05 → 06(`--fresh`) → 07 순서로 다시 실행한다.

## 데이터 주의사항

- 대여이력·날씨 CSV는 CP949, 공휴일·월별 이용정보 CSV는 UTF-8이다.
- 같은 대여소 2분 이내 반납이 2024·2025년은 0.01%, 2026년은 매달 약 2.8%다. 공식 월별 통계도 이 건을 빼고 센 값과 0.06% 이내로 일치한다.
- 2024·2025년 대여이력은 `자전거구분` 열이 하나 더 있고 결측이 `\N`으로 표시된다.
- 대여소 정보 xlsx는 헤더가 5줄이라 6행부터 데이터다.
- 날씨는 2024-12-31 01시 ~ 2025-01-01 00시, 2025-12-31 01시 ~ 2026-01-01 00시가 빠져 있다. 강수량 빈칸은 비가 오지 않은 시간이다.
