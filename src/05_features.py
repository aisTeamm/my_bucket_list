"""대여소×시간 표에 lag·이동평균·날씨·달력·대여소 feature를 붙인다.
출력: data/processed/features.parquet

예측 시점 T의 행은 [T, T+1) 구간의 대여량(rent)·반납량(ret)을 target으로 갖고,
feature는 모두 T 이전에 끝난 구간의 값이다. (날씨는 T 시각 관측값)
대여소 성격 feature는 학습 기간에 따라 달라지므로 06_train.py에서 붙인다.
"""
import json

import polars as pl

from common import GU_CODE, INTERIM, MODELS, PROCESSED, TARGET_GU


def main():
    sh = pl.read_parquet(INTERIM / "station_hour.parquet").sort("station_id", "ts")
    st = (pl.read_parquet(INTERIM / "stations.parquet").filter(pl.col("gu").is_in(TARGET_GU))
          .select("station_id", "lat", "lon", "n_docks", "gu").sort("station_id"))
    st = st.with_columns(pl.int_range(pl.len(), dtype=pl.Int32).alias("station_idx"),
                         pl.col("gu").replace_strict(GU_CODE, return_dtype=pl.Int8).alias("gu_code"))
    ctx = pl.read_parquet(INTERIM / "hourly_context.parquet")

    def lag(col, k):
        return pl.col(col).shift(k).over("station_id")

    feats = []
    for c, short in (("rent", "rent"), ("ret", "return")):
        for k in (1, 2, 3, 24, 168):
            feats.append(lag(c, k).cast(pl.Float32).alias(f"{short}_lag{k}"))
        feats.append(pl.mean_horizontal([lag(c, 24 * d) for d in range(1, 8)]).cast(pl.Float32)
                     .alias(f"{short}_mean7d_samehour"))
        feats.append(pl.sum_horizontal([lag(c, k) for k in (1, 2, 3)]).cast(pl.Float32).alias(f"{short}_sum3h"))
        feats.append(pl.mean_horizontal([lag(c, k) for k in range(1, 25)]).cast(pl.Float32).alias(f"{short}_mean24h"))
    df = (sh.with_columns(feats)
          .join(ctx, on="ts", how="left")
          .join(st.select("station_id", "station_idx", "lat", "lon", "n_docks", "gu_code"), on="station_id", how="left"))
    df.write_parquet(PROCESSED / "features.parquet", compression="zstd")
    st.write_parquet(MODELS / "stations.parquet")
    print(df.schema)
    print("행 수", df.height, "| lag168 있는 행", df.filter(pl.col("rent_lag168").is_not_null()).height)


if __name__ == "__main__":
    main()
