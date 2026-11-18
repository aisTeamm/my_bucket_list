"""Baseline, LightGBM(E1-E4), XGBoost·RF(E5), 서비스용(S1)을 학습·검증하고
가장 좋은 설정으로 2024.01-2026.03 전체를 다시 학습해 테스트(2026.04-06)를 한 번 평가한다.

실행: python 06_train.py            (이미 끝난 실험은 reports/experiments.csv에서 건너뜀)
      python 06_train.py --fresh    (처음부터)
"""
import json
import sys
import time
from datetime import datetime

import lightgbm as lgb
import numpy as np
import polars as pl
import xgboost as xgb
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_poisson_deviance

from common import (GU_CODE, INTERIM, MODELS, PROCESSED, REPORTS, TEST_END, TEST_START, TRAIN_END, VALID_END,
                    VALID_START)

TIME = ["hour", "dow", "month", "is_weekend", "is_holiday", "is_offday", "before_holiday", "after_holiday"]
LAG = [f"{p}_{s}" for p in ("rent", "return") for s in
       ("lag1", "lag2", "lag3", "lag24", "lag168", "mean7d_samehour", "sum3h", "mean24h")]
WEATHER = ["temp", "rain", "is_rain", "wind", "humidity"]
STATION = ["station_idx", "lat", "lon", "n_docks", "gu_code"]
PROFILE = ["station_mean_rent", "station_mean_ret", "rent_am_ratio", "rent_pm_ratio", "ret_am_ratio",
           "ret_pm_ratio", "offday_rent_ratio", "age_10s_ratio", "age_20s_ratio", "age_30s_ratio"]
CAT = ["station_idx", "gu_code"]
ALL = TIME + LAG + WEATHER + STATION + PROFILE

FEATSETS = {
    "E1": TIME + LAG,
    "E2": TIME + LAG + WEATHER,
    "E3": TIME + LAG + WEATHER + STATION + PROFILE,
    # 서비스용: 대여이력 lag 없이. 서비스 시점에 대여소별 시간당 대여·반납 건수를 공개 데이터로 얻을 수 없어서다.
    # 실시간 재고 API로는 순변화(반납 - 대여)만 근사할 수 있으므로, 운영용은 서울시설공단 내부 데이터로 E3를 써야 한다.
    # 자세한 내용은 backend/app/predictor.py 상단 주석 참고.
    "S1": TIME + WEATHER + STATION + PROFILE,
}
TARGETS = {"rent": "rent", "ret": "return"}  # target 열 -> 파일명

LGB_BASE = dict(learning_rate=0.05, num_leaves=127, min_data_in_leaf=100, feature_fraction=0.8,
                bagging_fraction=0.8, bagging_freq=1, num_threads=12, verbose=-1, seed=42,
                metric="l1", first_metric_only=True, max_cat_to_onehot=4, cat_smooth=10)
OBJECTIVES = {"poisson": dict(objective="poisson"),
              "tweedie": dict(objective="tweedie", tweedie_variance_power=1.2),
              "l2": dict(objective="regression")}
MAX_ROUNDS, EARLY = 3000, 100

EXP_CSV = REPORTS / "experiments.csv"


def ts(s):
    return datetime.fromisoformat(s)


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


# ---------- 데이터 ----------

def station_profile(sh: pl.DataFrame, end: datetime) -> pl.DataFrame:
    """end 이전 데이터로만 계산한 대여소 성격 feature."""
    tr = sh.filter(pl.col("ts") <= end)
    wk = pl.col("is_offday") == 0
    am, pm = pl.col("hour").is_in([7, 8]), pl.col("hour").is_in([18, 19])
    p = tr.group_by("station_id").agg(
        pl.col("rent").mean().alias("station_mean_rent"),
        pl.col("ret").mean().alias("station_mean_ret"),
        (pl.col("rent").filter(wk & am).sum() / pl.col("rent").sum()).alias("rent_am_ratio"),
        (pl.col("rent").filter(wk & pm).sum() / pl.col("rent").sum()).alias("rent_pm_ratio"),
        (pl.col("ret").filter(wk & am).sum() / pl.col("ret").sum()).alias("ret_am_ratio"),
        (pl.col("ret").filter(wk & pm).sum() / pl.col("ret").sum()).alias("ret_pm_ratio"),
        (pl.col("rent").filter(~wk).sum() / pl.col("rent").sum()).alias("offday_rent_ratio"),
    )
    age = (pl.read_parquet(INTERIM / "station_month_age.parquet").filter(pl.col("ym") <= end.strftime("%Y-%m"))
           .group_by("station_id").agg(pl.col("n_age", "n_10s", "n_20s", "n_30s").sum())
           .select("station_id", *[(pl.col(f"n_{a}") / pl.col("n_age")).alias(f"age_{a}_ratio")
                                   for a in ("10s", "20s", "30s")]))
    return p.join(age, on="station_id", how="left").with_columns(pl.all().exclude("station_id").cast(pl.Float32))


def load(profile_end: datetime):
    df = pl.read_parquet(PROCESSED / "features.parquet").filter(pl.col("rent_lag168").is_not_null())
    prof = station_profile(df.select("station_id", "ts", "rent", "ret", "hour", "is_offday"), profile_end)
    df = df.join(prof, on="station_id", how="left")
    return df, prof


def matrix(df: pl.DataFrame, cols):
    return df.select([pl.col(c).cast(pl.Float32) for c in cols]).to_numpy()


# ---------- 평가 ----------

def metrics(y, p):
    p = np.clip(p, 1e-6, None)
    return dict(mae=float(np.mean(np.abs(y - p))), rmse=float(np.sqrt(np.mean((y - p) ** 2))),
                poisson_dev=float(mean_poisson_deviance(y, p)))


def done_runs():
    if EXP_CSV.exists() and "--fresh" not in sys.argv:
        return pl.read_csv(EXP_CSV)
    return None


def save_run(row):
    new = pl.DataFrame([row])
    if EXP_CSV.exists():
        old = pl.read_csv(EXP_CSV)
        new = pl.concat([old, new], how="diagonal_relaxed")
    new.write_csv(EXP_CSV)


# ---------- 모델 ----------

def train_lgb(Xtr, ytr, Xva, yva, cols, obj, rounds=None):
    params = {**LGB_BASE, **OBJECTIVES[obj]}
    cat = [c for c in CAT if c in cols]
    dtr = lgb.Dataset(Xtr, ytr, feature_name=cols, categorical_feature=cat, free_raw_data=True)
    if rounds is not None:  # 최종 재학습: 검증 없이 정해진 횟수
        return lgb.train(params, dtr, num_boost_round=rounds,
                         callbacks=[lgb.log_evaluation(100)])
    dva = lgb.Dataset(Xva, yva, reference=dtr)
    return lgb.train(params, dtr, num_boost_round=MAX_ROUNDS, valid_sets=[dva], valid_names=["valid"],
                     callbacks=[lgb.early_stopping(EARLY, first_metric_only=True), lgb.log_evaluation(100)])


def train_xgb(Xtr, ytr, Xva, yva, cols):
    ftypes = ["c" if c in CAT else "q" for c in cols]
    dtr = xgb.QuantileDMatrix(Xtr, ytr, feature_names=cols, feature_types=ftypes, enable_categorical=True)
    dva = xgb.DMatrix(Xva, yva, feature_names=cols, feature_types=ftypes, enable_categorical=True)
    params = dict(objective="count:poisson", eta=0.05, tree_method="hist", grow_policy="lossguide", max_leaves=127,
                  max_depth=0, min_child_weight=10, subsample=0.8, colsample_bytree=0.8, nthread=12,
                  eval_metric="mae", seed=42, max_cat_to_onehot=4)
    bst = xgb.train(params, dtr, MAX_ROUNDS, evals=[(dva, "valid")], early_stopping_rounds=EARLY, verbose_eval=100)
    return bst, bst.predict(dva, iteration_range=(0, bst.best_iteration + 1)), bst.best_iteration + 1


def main():
    done = done_runs()

    def is_done(exp, target):
        return done is not None and done.filter((pl.col("exp") == exp) & (pl.col("target") == target)).height > 0

    # ===== 1) 실험: 학습 ~2025.12 / 검증 2026.01-03 =====
    log("데이터 읽는 중")
    df, _ = load(ts(TRAIN_END))
    tr_mask = (df["ts"] <= ts(TRAIN_END)).to_numpy()
    va_mask = ((df["ts"] >= ts(VALID_START)) & (df["ts"] <= ts(VALID_END))).to_numpy()
    X = matrix(df, ALL)
    Y = {t: df[t].cast(pl.Float32).to_numpy() for t in TARGETS}
    log(f"학습 {tr_mask.sum():,}행 / 검증 {va_mask.sum():,}행 / feature {len(ALL)}개")
    Xtr_all, Xva_all = X[tr_mask], X[va_mask]

    def cols_idx(cols):
        return [ALL.index(c) for c in cols]

    for t, short in TARGETS.items():
        yva = Y[t][va_mask]
        for name, col in (("B1_lag168", f"{short}_lag168"), ("B2_mean7d", f"{short}_mean7d_samehour")):
            if not is_done(name, t):
                p = Xva_all[:, ALL.index(col)]
                save_run(dict(exp=name, target=t, model="baseline", features=col, best_iter=0, sec=0,
                              **metrics(yva, p)))
                log(name, t, metrics(yva, p))

    runs = [("E1", "E1", "poisson"), ("E2", "E2", "poisson"), ("E3", "E3", "poisson"),
            ("E4_tweedie", "E3", "tweedie"), ("E4_l2", "E3", "l2"), ("S1", "S1", "poisson")]
    for exp, fs, obj in runs:
        cols = FEATSETS[fs]
        idx = cols_idx(cols)
        for t in TARGETS:
            if is_done(exp, t):
                continue
            log(f"=== {exp} {t} ({obj}, feature {len(cols)}개) ===")
            t0 = time.time()
            m = train_lgb(Xtr_all[:, idx], Y[t][tr_mask], Xva_all[:, idx], Y[t][va_mask], cols, obj)
            p = m.predict(Xva_all[:, idx], num_iteration=m.best_iteration)
            r = dict(exp=exp, target=t, model=f"lgbm_{obj}", features=fs, best_iter=m.best_iteration,
                     sec=round(time.time() - t0), **metrics(Y[t][va_mask], p))
            save_run(r)
            log(r)

    # E5: XGBoost, Random Forest (E3 feature)
    cols = FEATSETS["E3"]
    idx = cols_idx(cols)
    for t in TARGETS:
        if not is_done("E5_xgb", t):
            log(f"=== E5_xgb {t} ===")
            t0 = time.time()
            _, p, it = train_xgb(Xtr_all[:, idx], Y[t][tr_mask], Xva_all[:, idx], Y[t][va_mask], cols)
            r = dict(exp="E5_xgb", target=t, model="xgb_poisson", features="E3", best_iter=it,
                     sec=round(time.time() - t0), **metrics(Y[t][va_mask], p))
            save_run(r)
            log(r)
        if not is_done("E5_rf", t):
            log(f"=== E5_rf {t} (학습 2,000,000행 표본) ===")
            t0 = time.time()
            rng = np.random.default_rng(42)
            tr_idx = np.flatnonzero(tr_mask)
            s = rng.choice(tr_idx, size=min(2_000_000, tr_idx.size), replace=False)
            rf = RandomForestRegressor(n_estimators=100, min_samples_leaf=50, max_features=0.33, n_jobs=12,
                                       random_state=42)
            rf.fit(X[s][:, idx], Y[t][s])
            p = rf.predict(Xva_all[:, idx])
            r = dict(exp="E5_rf", target=t, model="random_forest", features="E3", best_iter=100,
                     sec=round(time.time() - t0), **metrics(Y[t][va_mask], p))
            save_run(r)
            log(r)
            del rf

    # ===== 2) 최종 모델: 학습 ~2026.03 전체, 테스트 2026.04-06 =====
    res = pl.read_csv(EXP_CSV)
    lgb_e3 = res.filter(pl.col("exp").is_in(["E3", "E4_tweedie", "E4_l2"]))
    best = (lgb_e3.group_by("exp", "model").agg(pl.col("mae").mean()).sort("mae").row(0, named=True))
    best_obj = best["model"].replace("lgbm_", "")
    log(f"검증 MAE 기준 최적 목적함수: {best_obj} ({best['exp']})")

    del X, df, Xtr_all, Xva_all
    df, prof = load(ts(VALID_END))
    fit_mask = (df["ts"] <= ts(VALID_END)).to_numpy()
    te_mask = ((df["ts"] >= ts(TEST_START)) & (df["ts"] <= ts(TEST_END))).to_numpy()
    X = matrix(df, ALL)
    Y = {t: df[t].cast(pl.Float32).to_numpy() for t in TARGETS}
    test = df.filter(pl.Series(te_mask)).select("station_id", "ts", "rent", "ret", "hour", "dow", "is_offday",
                                                "is_rain", "rain", "gu_code")
    extra = fit_mask.sum() / tr_mask.sum()  # 데이터가 늘어난 만큼 라운드 수를 늘림
    test_rows, spec_models = [], {}
    for kind, fs, obj in (("main", "E3", best_obj), ("service", "S1", "poisson")):
        cols = FEATSETS[fs]
        idx = cols_idx(cols)
        for t, short in TARGETS.items():
            exp = best["exp"] if kind == "main" else "S1"
            it = int(res.filter((pl.col("exp") == exp) & (pl.col("target") == t))["best_iter"][0])
            rounds = max(100, int(round(it * extra)))
            log(f"=== 최종 {kind} {t} ({obj}, {rounds}라운드) ===")
            m = train_lgb(X[fit_mask][:, idx], Y[t][fit_mask], None, None, cols, obj, rounds=rounds)
            fname = f"{short}_model.txt" if kind == "main" else f"service_{short}_model.txt"
            # LightGBM C++ 저장은 한글 경로에 못 쓰므로 문자열로 받아 저장 (불러올 때: lgb.Booster(model_str=...))
            (MODELS / fname).write_text(m.model_to_string(), encoding="utf-8")
            spec_models[fname] = dict(target=t, objective=obj, features=fs, rounds=rounds)
            p = m.predict(X[te_mask][:, idx])
            col = f"pred_{t}" if kind == "main" else f"svc_{t}"
            test = test.with_columns(pl.Series(col, p.astype(np.float32)))
            test_rows.append(dict(model=f"{kind}_lgbm_{obj}", target=t, **metrics(Y[t][te_mask], p)))
            imp = pl.DataFrame({"feature": cols, "gain": m.feature_importance("gain")}).sort("gain", descending=True)
            imp.write_csv(REPORTS / f"importance_{fname.replace('.txt', '')}.csv")
    for t, short in TARGETS.items():
        for name, col in (("baseline_lag168", f"{short}_lag168"), ("baseline_mean7d", f"{short}_mean7d_samehour")):
            p = X[te_mask][:, ALL.index(col)]
            test = test.with_columns(pl.Series(f"{name}_{t}", p))
            test_rows.append(dict(model=name, target=t, **metrics(Y[t][te_mask], p)))
    tm = pl.DataFrame(test_rows)
    tm.write_csv(REPORTS / "test_metrics.csv")
    test.write_parquet(PROCESSED / "test_predictions.parquet")
    prof.write_parquet(MODELS / "station_profile.parquet")

    spec = dict(
        created=datetime.now().isoformat(timespec="seconds"),
        lightgbm_version=lgb.__version__,
        fit_period=["2024-01-08", VALID_END], test_period=[TEST_START, TEST_END],
        profile_period_end=VALID_END,
        feature_sets={k: FEATSETS[k] for k in ("E3", "S1")},
        categorical=CAT, gu_code=GU_CODE,
        station_idx="models/stations.parquet 의 station_id -> station_idx",
        models=spec_models,
        note="feature 순서는 feature_sets 목록 순서 그대로. 예측 시점 T의 행은 [T, T+1) 구간을 예측.",
    )
    (MODELS / "feature_spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    log("테스트 결과")
    print(tm)


if __name__ == "__main__":
    main()
