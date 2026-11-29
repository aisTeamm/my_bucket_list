"""대여이력 월별 CSV(ZIP 안 포함)를 읽어 정제한 뒤 data/interim/rentals/YYMM.parquet로 저장한다.

필요한 열(일시, 대여소번호, 이용시간, 거리, 생년)은 모두 ASCII라 인코딩 변환 없이 읽는다.
열 위치는 2024~2026 파일에서 동일하다(2024·2025는 끝에 자전거구분 열이 하나 더 있음).
"""
import re
import sys
import zipfile

import polars as pl

from common import INTERIM, RAW, REPORTS, SHORT_RETURN_SEC

OUT = INTERIM / "rentals"
OUT.mkdir(parents=True, exist_ok=True)

# 열 위치: 이름
COLS = {1: "rent_time", 2: "rent_st", 5: "return_time", 6: "return_st",
        9: "dur_min", 10: "dist_m", 11: "birth"}


def sources():
    """(YYMM, 바이트를 돌려주는 함수) 목록."""
    for z in sorted((RAW / "rentals").glob("*.zip")):
        zf = zipfile.ZipFile(z)
        for info in zf.infolist():
            m = re.search(r"_(\d{4})\.csv$", info.filename)
            if m:
                yield m.group(1), (lambda zf=zf, info=info: zf.read(info))
    for c in sorted((RAW / "rentals").glob("*.csv")):
        m = re.search(r"_(\d{4})\.csv$", c.name)
        if m:
            yield m.group(1), (lambda c=c: c.read_bytes())


def load(raw: bytes) -> pl.DataFrame:
    df = pl.read_csv(raw, encoding="utf8-lossy", infer_schema=False,
                     columns=list(COLS), null_values=["\\N", ""], quote_char='"')
    df.columns = list(COLS.values())
    fmt = "%Y-%m-%d %H:%M:%S"
    return df.select(
        pl.col("rent_time").str.strptime(pl.Datetime("us"), fmt, strict=False),
        pl.col("rent_st").str.strip_chars().cast(pl.Int32, strict=False),
        pl.col("return_time").str.strptime(pl.Datetime("us"), fmt, strict=False),
        pl.col("return_st").str.strip_chars().cast(pl.Int32, strict=False),
        pl.col("dur_min").cast(pl.Float32, strict=False),
        pl.col("dist_m").cast(pl.Float32, strict=False),
        pl.col("birth").cast(pl.Int16, strict=False),
    )


def main():
    stats = []
    for yymm, read in sources():
        out = OUT / f"{yymm}.parquet"
        if out.exists() and "--force" not in sys.argv:
            print(f"[건너뜀] {yymm}")
            continue
        df = load(read())
        n0 = df.height
        bad_rent = df["rent_time"].is_null() | df["rent_st"].is_null()
        df = df.filter(~bad_rent)
        gap = (pl.col("return_time") - pl.col("rent_time")).dt.total_seconds()
        short = (pl.col("rent_st") == pl.col("return_st")) & (gap <= SHORT_RETURN_SEC)
        n_short = df.select(short.fill_null(False).sum()).item()
        df = df.filter(~short.fill_null(False))
        n_noret = df.select((pl.col("return_time").is_null() | pl.col("return_st").is_null()).sum()).item()
        n_dist0 = df.select((pl.col("dist_m") == 0).sum()).item()
        df.write_parquet(out, compression="zstd")
        s = dict(yymm=yymm, rows_raw=n0, bad_rent=int(bad_rent.sum()), short_same_station=n_short,
                 short_ratio=round(n_short / n0, 4), no_return=n_noret, dist0_ratio=round(n_dist0 / df.height, 4),
                 rows_clean=df.height)
        stats.append(s)
        print(s, flush=True)
    if stats:
        p = REPORTS / "cleaning_stats.csv"
        new = pl.DataFrame(stats)
        if p.exists():
            old = pl.read_csv(p, schema_overrides={"yymm": pl.Utf8})
            new = pl.concat([old.filter(~pl.col("yymm").is_in(new["yymm"].implode())), new])
        new.sort("yymm").write_csv(p)


if __name__ == "__main__":
    main()
