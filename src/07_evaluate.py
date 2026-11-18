"""테스트 예측(2026.04-06)을 구간별로 분석하고 순유출 상위 20 일치도(Precision@20)를 계산한다.
출력: reports/test_segments.csv, reports/test_precision_at20.csv, reports/*.png
"""
import matplotlib
import numpy as np
import polars as pl

from common import GU_CODE, PROCESSED, REPORTS

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False

MODELS = {"main": "pred", "service": "svc", "baseline_lag168": "baseline_lag168", "baseline_mean7d": "baseline_mean7d"}
GU_NAME = {v: k for k, v in GU_CODE.items()}


def main():
    df = pl.read_parquet(PROCESSED / "test_predictions.parquet")
    commute = pl.col("hour").is_in([7, 8, 18, 19]) & (pl.col("is_offday") == 0)
    df = df.with_columns(
        pl.when(commute).then(pl.lit("출퇴근")).otherwise(pl.lit("기타")).alias("seg_time"),
        pl.when(pl.col("is_offday") == 1).then(pl.lit("휴일")).otherwise(pl.lit("평일")).alias("seg_day"),
        pl.when(pl.col("is_rain") == 1).then(pl.lit("비")).otherwise(pl.lit("비 안 옴")).alias("seg_rain"),
        pl.col("gu_code").replace_strict(GU_NAME, return_dtype=pl.Utf8).alias("seg_gu"),
        pl.lit("전체").alias("seg_all"),
    )

    rows = []
    for seg in ("seg_all", "seg_time", "seg_day", "seg_rain", "seg_gu"):
        aggs = [pl.len().alias("rows")]
        for t in ("rent", "ret"):
            aggs.append(pl.col(t).mean().alias(f"{t}_actual_mean"))
            for name, pre in MODELS.items():
                aggs.append((pl.col(t) - pl.col(f"{pre}_{t}")).abs().mean().alias(f"{t}_mae_{name}"))
        g = df.group_by(pl.col(seg).alias("value")).agg(aggs).with_columns(pl.lit(seg[4:]).alias("segment"))
        rows.append(g)
    seg = pl.concat(rows).select("segment", "value", pl.all().exclude("segment", "value")).sort("segment", "value")
    seg.write_csv(REPORTS / "test_segments.csv")
    with pl.Config(tbl_cols=20, tbl_width_chars=250, float_precision=3):
        print(seg)

    # 순유출 상위 20 일치도
    k = 20
    prec = []
    act = (pl.col("rent") - pl.col("ret"))
    base = df.with_columns(act.alias("net"))
    for name, pre in MODELS.items():
        d = base.with_columns((pl.col(f"{pre}_rent") - pl.col(f"{pre}_ret")).alias("pnet"))
        d = d.with_columns(pl.col("net").rank("ordinal", descending=True).over("ts").alias("r_act"),
                           pl.col("pnet").rank("ordinal", descending=True).over("ts").alias("r_pred"))
        per_ts = (d.group_by("ts", "hour", "is_offday")
                  .agg(((pl.col("r_act") <= k) & (pl.col("r_pred") <= k)).sum().alias("hit"),
                       (pl.col("net") > 0).sum().alias("n_pos")))
        for label, f in (("전체 시간", pl.lit(True)), ("07-22시", pl.col("hour").is_between(7, 22)),
                         ("평일 출근 7-8시", pl.col("hour").is_in([7, 8]) & (pl.col("is_offday") == 0)),
                         ("평일 퇴근 18-19시", pl.col("hour").is_in([18, 19]) & (pl.col("is_offday") == 0))):
            sub = per_ts.filter(f)
            prec.append(dict(model=name, hours=label, n_hours=sub.height,
                             precision_at20=round(float(sub["hit"].mean()) / k, 4)))
    pt = pl.DataFrame(prec).pivot(on="model", index="hours", values="precision_at20")
    pt.write_csv(REPORTS / "test_precision_at20.csv")
    print(pt)

    # 그래프 1: 일별 합계
    daily = (df.group_by(pl.col("ts").dt.date().alias("d"))
             .agg(pl.col("rent").sum(), pl.col("pred_rent").sum(), pl.col("svc_rent").sum()).sort("d"))
    fig, ax = plt.subplots(figsize=(11, 4))
    ax.plot(daily["d"], daily["rent"], label="실제", color="#333")
    ax.plot(daily["d"], daily["pred_rent"], label="주력 모델(lag 포함)", color="#2a6fdb")
    ax.plot(daily["d"], daily["svc_rent"], label="서비스 모델(lag 없음)", color="#e07b39", alpha=0.8)
    ax.set_title("테스트 기간 일별 대여량 합계 (3개 구)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(REPORTS / "test_daily_rent.png", dpi=120)

    # 그래프 2: 시간대별 MAE
    hourly = (df.group_by("hour").agg([(pl.col("rent") - pl.col(f"{p}_rent")).abs().mean().alias(n)
                                       for n, p in MODELS.items()]).sort("hour"))
    fig, ax = plt.subplots(figsize=(11, 4))
    w = 0.2
    for i, n in enumerate(MODELS):
        ax.bar(np.arange(24) + (i - 1.5) * w, hourly[n], width=w, label=n)
    ax.set_xticks(range(24))
    ax.set_xlabel("시")
    ax.set_ylabel("대여량 MAE")
    ax.set_title("시간대별 대여량 MAE (테스트)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(REPORTS / "test_hourly_mae_rent.png", dpi=120)
    print("그래프 저장 완료")


if __name__ == "__main__":
    main()
