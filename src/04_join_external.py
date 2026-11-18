"""시간별 날씨·달력 표를 만든다. 출력: data/interim/hourly_context.parquet

- 날씨: ASOS 서울(108). 강수량 빈칸은 0, 나머지 결측·누락 시간은 선형 보간(양 끝은 가까운 값).
- 공휴일: data/raw/holidays (UTF-8). 주말 또는 공휴일이면 휴무일(is_offday).
"""
from datetime import datetime, timedelta

import polars as pl

from common import END, INTERIM, RAW, START


def weather():
    frames = []
    for p in sorted((RAW / "weather").glob("*.csv")):
        df = pl.read_csv(p, encoding="utf8-lossy", infer_schema=False, columns=[2, 3, 4, 5, 6])
        df.columns = ["ts", "temp", "rain", "wind", "humidity"]
        frames.append(df)
    w = (pl.concat(frames)
         .with_columns(pl.col("ts").str.strptime(pl.Datetime("us"), "%Y-%m-%d %H:%M"),
                       *[pl.col(c).cast(pl.Float32, strict=False) for c in ["temp", "rain", "wind", "humidity"]])
         .unique("ts").sort("ts"))
    grid = pl.DataFrame({"ts": pl.datetime_range(datetime.fromisoformat(START), datetime.fromisoformat(END),
                                                 "1h", eager=True)})
    g = grid.join(w, on="ts", how="left")
    missing = g.filter(pl.col("temp").is_null()).height
    rain_missing_hours = g["rain"].is_null() & g["temp"].is_null()
    g = g.with_columns(
        pl.when(rain_missing_hours).then(None).otherwise(pl.col("rain").fill_null(0)).alias("rain"),
        pl.col("temp").is_null().alias("weather_filled"),
    )
    g = g.with_columns(*[pl.col(c).interpolate().forward_fill().backward_fill() for c in
                         ["temp", "rain", "wind", "humidity"]])
    g = g.with_columns((pl.col("rain") > 0).cast(pl.Int8).alias("is_rain"))
    print("날씨 누락 시간(보간함):", missing)
    return g


def calendar(ts: pl.DataFrame):
    hol = pl.read_csv(RAW / "holidays" / "공휴일_2024-2026.csv", encoding="utf8-lossy")
    hol_dates = set(datetime.strptime(d, "%Y-%m-%d").date() for d in hol[hol.columns[0]])
    d0, d1 = datetime.fromisoformat(START).date() - timedelta(days=1), datetime.fromisoformat(END).date() + timedelta(days=1)
    days, d = [], d0
    while d <= d1:
        days.append(d)
        d += timedelta(days=1)
    off = {d: (d.weekday() >= 5 or d in hol_dates) for d in days}
    rows = []
    for d in days[1:-1]:
        prev_, next_ = d - timedelta(days=1), d + timedelta(days=1)
        rows.append(dict(date=d, is_holiday=int(d in hol_dates), is_offday=int(off[d]),
                         before_holiday=int(not off[d] and off[next_]),
                         after_holiday=int(not off[d] and off[prev_])))
    cal = pl.DataFrame(rows)
    return (ts.with_columns(pl.col("ts").dt.date().alias("date"))
            .join(cal, on="date", how="left")
            .with_columns(pl.col("ts").dt.hour().cast(pl.Int8).alias("hour"),
                          (pl.col("ts").dt.weekday() - 1).cast(pl.Int8).alias("dow"),
                          pl.col("ts").dt.month().cast(pl.Int8).alias("month"),
                          (pl.col("ts").dt.weekday() >= 6).cast(pl.Int8).alias("is_weekend"))
            .drop("date"))


def main():
    ctx = calendar(weather())
    ctx.write_parquet(INTERIM / "hourly_context.parquet")
    print(ctx.head(3))
    print("행 수", ctx.height, "| 공휴일 시간", ctx["is_holiday"].sum() // 24, "일")


if __name__ == "__main__":
    main()
