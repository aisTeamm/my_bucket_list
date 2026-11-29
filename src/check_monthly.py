"""대여이력 집계를 공식 월별 이용정보(2026.01-06)와 비교한다. 결과: reports/check_monthly.csv"""
import polars as pl

from common import INTERIM, RAW, REPORTS, TARGET_GU

m = pl.read_csv(next((RAW / "monthly").glob("*.csv")), encoding="utf8-lossy", infer_schema=False)
m.columns = ["gu", "name", "ym", "rent_official", "ret_official"]
m = (m.filter(pl.col("gu").is_in(TARGET_GU))
     .with_columns(pl.col("name").str.extract(r"^(\d+)\.").cast(pl.Int32).alias("station_id"),
                   (pl.col("ym").str.slice(0, 4) + "-" + pl.col("ym").str.slice(4, 2)).alias("ym"),
                   pl.col("rent_official").cast(pl.Int64), pl.col("ret_official").cast(pl.Int64)))
ours = (pl.read_parquet(INTERIM / "station_hour.parquet")
        .group_by("station_id", pl.col("ts").dt.strftime("%Y-%m").alias("ym"))
        .agg(pl.col("rent").sum().cast(pl.Int64), pl.col("ret").sum().cast(pl.Int64)))
# 2분 이내 같은 대여소 반납을 포함한 원 집계
raw = (pl.scan_parquet(INTERIM / "rentals" / "26*.parquet").collect())
j = m.join(ours, on=["station_id", "ym"], how="left")
summary = (j.group_by("ym").agg(pl.col("rent_official").sum(), pl.col("rent").sum(), pl.col("ret_official").sum(),
                                pl.col("ret").sum(), pl.col("rent").is_null().sum().alias("unmatched"))
           .with_columns((pl.col("rent") / pl.col("rent_official")).round(4).alias("rent_ratio"),
                         (pl.col("ret") / pl.col("ret_official")).round(4).alias("ret_ratio"))
           .sort("ym"))
print(summary)
summary.write_csv(REPORTS / "check_monthly.csv")
