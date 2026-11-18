"""서비스 모델(S1)로 대여소별 다음 1시간 대여·반납량을 예측한다.

feature 계산 규칙은 src/04_join_external.py(학습 코드)와 같아야 한다.

[데이터 한계 — 운영 전 반드시 해결]
정확도가 더 높은 E3 모델은 대여소별 1시간 단위 대여 건수·반납 건수(직전 168시간)가 필요하지만,
공개 데이터로는 이 값을 실시간으로 얻을 수 없어 lag 없는 S1을 쓴다.
- 대여이력 CSV(열린데이터광장)는 수개월 늦게 공개된다.
- 실시간 대여정보 API(bikeList)는 현재 재고만 준다. 재고 스냅샷 차이로는 순변화(반납 - 대여)만
  근사할 수 있고 트럭 재배치 이동도 섞이므로, 공개 API는 데모용 근사로만 쓴다.
- 실제 운영 서비스는 서울시설공단 내부 데이터(대여소별 실시간 대여·반납 집계)를 받아
  E3 기준으로 개발해야 한다.
"""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import holidays
import lightgbm as lgb
import polars as pl

MODELS = Path(__file__).resolve().parents[2] / "models"
_KR = holidays.KR()


def _off(d: date) -> bool:
    return d.weekday() >= 5 or d in _KR


def calendar_features(ts: datetime) -> dict:
    d = ts.date()
    off = _off(d)
    return dict(
        hour=ts.hour, dow=d.weekday(), month=ts.month, is_weekend=int(d.weekday() >= 5),
        is_holiday=int(d in _KR), is_offday=int(off),
        before_holiday=int(not off and _off(d + timedelta(days=1))),
        after_holiday=int(not off and _off(d - timedelta(days=1))),
    )


class Predictor:
    def __init__(self, models_dir: Path = MODELS):
        spec = json.loads((models_dir / "feature_spec.json").read_text(encoding="utf-8"))
        self.cols = spec["feature_sets"]["S1"]
        self.rent = lgb.Booster(model_str=(models_dir / "service_rent_model.txt").read_text(encoding="utf-8"))
        self.ret = lgb.Booster(model_str=(models_dir / "service_return_model.txt").read_text(encoding="utf-8"))
        st = pl.read_parquet(models_dir / "stations.parquet").sort("station_idx")
        prof = pl.read_parquet(models_dir / "station_profile.parquet").with_columns(pl.col("station_id").cast(pl.Int64))
        # 프로필이 없는 대여소는 NaN으로 두고 LightGBM 결측 처리에 맡긴다
        self.table = st.join(prof, on="station_id", how="left")
        self._st = st

    def stations(self) -> list[dict]:
        return self._st.select("station_id", "gu", "lat", "lon", "n_docks").to_dicts()

    def predict(self, ts: datetime, weather: dict) -> list[dict]:
        rain = float(weather["rain"])
        const = {**calendar_features(ts), "temp": weather["temp"], "rain": rain, "is_rain": int(rain > 0),
                 "wind": weather["wind"], "humidity": weather["humidity"]}
        df = self.table.with_columns(*[pl.lit(v).alias(k) for k, v in const.items()])
        X = df.select([pl.col(c).cast(pl.Float32) for c in self.cols]).to_numpy()
        rent, ret = self.rent.predict(X), self.ret.predict(X)
        return [dict(station_id=s, rent=float(a), ret=float(b), net_out=float(a - b))
                for s, a, b in zip(df["station_id"].to_list(), rent, ret)]
