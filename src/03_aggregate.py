"""대상 대여소의 시간별 대여량·반납량을 집계하고, 활동 기간 안에서만 0을 채운다.

- 대여: (대여 대여소, 대여일시의 정시)
- 반납: 서울 전체 이력에서 (반납 대여소, 반납일시의 정시)로 센 뒤 대상 대여소만 남김
- 활동 기간: 대여소가 처음 이용된 시각 ~ 마지막으로 이용된 시각
출력: data/interim/station_hour.parquet, data/interim/station_month_age.parquet
"""
from datetime import datetime

import polars as pl

from common import END, INTERIM, START, TARGET_GU

T0 = datetime.fromisoformat(START)
T1 = datetime.fromisoformat(END)


def main():
    st = pl.read_parquet(INTERIM / "stations.parquet").filter(pl.col("gu").is_in(TARGET_GU))
    ids = st["station_id"].implode()
    lf = pl.scan_parquet(INTERIM / "rentals" / "*.parquet")

    rent = (lf.filter(pl.col("rent_st").is_in(ids))
            .with_columns(pl.col("rent_time").dt.truncate("1h").alias("ts"))
            .filter(pl.col("ts").is_between(T0, T1))
            .group_by(pl.col("rent_st").alias("station_id"), "ts").agg(pl.len().cast(pl.Int32).alias("rent"))
            .collect())
    ret = (lf.filter(pl.col("return_st").is_in(ids) & pl.col("return_time").is_not_null())
           .with_columns(pl.col("return_time").dt.truncate("1h").alias("ts"))
           .filter(pl.col("ts").is_between(T0, T1))
           .group_by(pl.col("return_st").alias("station_id"), "ts").agg(pl.len().cast(pl.Int32).alias("ret"))
           .collect())

    # 연령: 대여 시점 기준 만 나이 대략값(연도 차)
    age = (lf.filter(pl.col("rent_st").is_in(ids) & pl.col("rent_time").is_between(T0, T1))
           .with_columns((pl.col("rent_time").dt.year() - pl.col("birth").cast(pl.Int32)).alias("age"),
                         pl.col("rent_time").dt.strftime("%Y-%m").alias("ym"))
           .group_by(pl.col("rent_st").alias("station_id"), "ym")
           .agg(pl.len().alias("n"),
                pl.col("age").is_between(10, 90).sum().alias("n_age"),
                pl.col("age").is_between(10, 19).sum().alias("n_10s"),
                pl.col("age").is_between(20, 29).sum().alias("n_20s"),
                pl.col("age").is_between(30, 39).sum().alias("n_30s"),
                pl.col("age").is_between(40, 90).sum().alias("n_40p"))
           .collect())
    age.write_parquet(INTERIM / "station_month_age.parquet")

    both = pl.concat([rent.select("station_id", "ts"), ret.select("station_id", "ts")])
    window = both.group_by("station_id").agg(pl.col("ts").min().alias("first"), pl.col("ts").max().alias("last"))
    grid = (window.with_columns(pl.datetime_ranges("first", "last", "1h").alias("ts"))
            .explode("ts").select("station_id", "ts"))
    out = (grid.join(rent, on=["station_id", "ts"], how="left")
           .join(ret, on=["station_id", "ts"], how="left")
           .with_columns(pl.col("rent").fill_null(0), pl.col("ret").fill_null(0))
           .sort("station_id", "ts"))
    out.write_parquet(INTERIM / "station_hour.parquet")

    print("대상 대여소(마스터)", st.height, "/ 이용 기록 있는 대여소", window.height)
    print("행 수", out.height, "| 대여 합", out["rent"].sum(), "| 반납 합", out["ret"].sum())
    print("활동 시작이 2024-01-08 이후인 대여소", window.filter(pl.col("first") > datetime(2024, 1, 8)).height,
          "| 종료가 2026-06-23 이전인 대여소", window.filter(pl.col("last") < datetime(2026, 6, 23)).height)
    print(out.group_by(pl.col("ts").dt.strftime("%Y-%m").alias("ym")).agg(pl.col("rent").sum(), pl.col("ret").sum())
          .sort("ym"))


if __name__ == "__main__":
    main()
