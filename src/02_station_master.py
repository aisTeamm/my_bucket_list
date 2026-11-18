"""대여소 정보 5개 시점을 합쳐 data/interim/stations.parquet를 만든다.

xlsx는 헤더가 5줄이라 6행부터 데이터. 열: 번호, 이름, 자치구, 주소, 위도, 경도, 설치시기, LCD 거치대, QR 거치대, 운영방식.
같은 번호는 가장 최근 시점 값을 쓰고, 위치·거치대 수가 바뀌었는지 기록한다.
"""
import re

import openpyxl
import polars as pl

from common import INTERIM, RAW


def read_snapshot(path):
    m = re.search(r"\((\d+)\.(\d+)월", path.name)
    snap = f"20{m.group(1)}-{int(m.group(2)):02d}"
    ws = openpyxl.load_workbook(path, read_only=True).active
    rows = []
    for r in ws.iter_rows(min_row=6, values_only=True):
        if r[0] is None:
            continue
        try:
            sid = int(str(r[0]).strip())
        except ValueError:
            continue
        lcd = r[7] if isinstance(r[7], (int, float)) else 0
        qr = r[8] if isinstance(r[8], (int, float)) else 0
        rows.append(dict(station_id=sid, name=str(r[1] or "").strip(), gu=str(r[2] or "").strip(),
                         lat=float(r[4]) if r[4] else None, lon=float(r[5]) if r[5] else None,
                         n_docks=int(lcd + qr), snapshot=snap))
    return pl.DataFrame(rows)


def main():
    snaps = pl.concat([read_snapshot(p) for p in sorted((RAW / "stations").glob("*.xlsx"))])
    snaps = snaps.unique(["station_id", "snapshot"], keep="first")
    agg = (snaps.sort("snapshot").group_by("station_id").agg(
        pl.col("name").last(), pl.col("gu").last(), pl.col("lat").last(), pl.col("lon").last(),
        pl.col("n_docks").last(),
        pl.col("snapshot").first().alias("first_snapshot"),
        pl.col("snapshot").last().alias("last_snapshot"),
        pl.col("snapshot").n_unique().alias("n_snapshots"),
        (pl.col("lat").round(4).n_unique() > 1).alias("moved"),
        (pl.col("n_docks").n_unique() > 1).alias("docks_changed"),
        pl.col("gu").unique().alias("gu_all"),
    ))
    agg.write_parquet(INTERIM / "stations.parquet")
    print(agg.group_by("gu").len().sort("len", descending=True).head(30))
    print("전체", agg.height, "/ 26.6월 기준 대상 구",
          snaps.filter((pl.col("snapshot") == "2026-06") & pl.col("gu").is_in(["영등포구", "마포구", "강서구"])).height)


if __name__ == "__main__":
    main()
