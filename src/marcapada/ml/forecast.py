"""Prakiraan permintaan (unit terjual) per cabang per jam, horizon 7 hari.

Alur eksperimen: Baseline -> Model/Improvement -> Comparison -> Model Terpilih
  B1  Seasonal naive         : nilai jam yang sama 7 hari lalu
  B2  Rata-rata 4 minggu     : rata-rata jam yang sama 7/14/21/28 hari lalu
  M1  Ridge Regression       : multi-fitur (kalender + lag), tanpa fitur eksternal
  M2  Random Forest          : multi-fitur, tanpa fitur eksternal
  M3  XGBoost                : multi-fitur, tanpa fitur eksternal (dituning, rolling-origin CV)
  M4  XGBoost + eksternal    : M3 + hari libur/cuti bersama/Ramadan/cuaca (Open-Meteo)
  M5  XGBoost target rasio   : memprediksi y / level_7d_store lalu dikali balik -> menangani
                               tren/pergeseran level penjualan (dituning terpisah)
  M6  XGBoost rasio + eksternal
Validasi: rolling-origin CV 4 lipatan x 14 hari (seleksi & tuning) + hold-out
temporal 28 hari terakhir (evaluasi akhir, tidak dipakai untuk memilih model).
"""
from __future__ import annotations

import json
import logging
import pickle
from datetime import timedelta
from itertools import product

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.compose import ColumnTransformer
from sqlalchemy import text
from xgboost import XGBRegressor

from ..config import get_settings
from ..db import copy_dataframe, get_engine, read_sql
from ..ops import record_lineage, to_json, tracked_task
from .features import BASE_FEATURES, EXTERNAL_FEATURES, TARGET, model_frame
from .metrics import regression_metrics

log = logging.getLogger("marcapada.ml.forecast")
TEST_DAYS = 28
CV_FOLDS = 4
CV_DAYS = 14
BARISTA_CAPACITY = 25  # unit per barista per jam (asumsi operasional, dapat diubah)
SEED = 42


def _ridge():
    cat = ["hour", "day_of_week"]
    num = [f for f in BASE_FEATURES if f not in cat]
    pre = ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore"), cat),
                             ("num", StandardScaler(), num)])
    return make_pipeline(pre, Ridge(alpha=1.0))


def _xgb(params: dict) -> XGBRegressor:
    return XGBRegressor(objective="reg:squarederror", random_state=SEED, n_jobs=2, **params)


XGB_GRID = {"n_estimators": [300, 600], "max_depth": [4, 6], "learning_rate": [0.03, 0.06],
            "subsample": [0.9], "colsample_bytree": [0.9], "min_child_weight": [3]}


def folds(dates: pd.Series, test_start: pd.Timestamp):
    """Rolling-origin: validasi 14 hari, mundur dari awal hold-out."""
    out = []
    for i in range(CV_FOLDS, 0, -1):
        v_end = test_start - timedelta(days=1 + CV_DAYS * (i - 1))
        v_start = v_end - timedelta(days=CV_DAYS - 1)
        out.append((dates < v_start, (dates >= v_start) & (dates <= v_end)))
    return out


def fit_predict(name: str, tr: pd.DataFrame, te: pd.DataFrame, params: dict | None = None) -> np.ndarray:
    if name == "B1_seasonal_naive":
        return te["lag_7d"].to_numpy(float)
    if name == "B2_mean_4_minggu":
        return te["mean_4w_same_hour"].to_numpy(float)
    if name == "M1_ridge":
        m = _ridge().fit(tr[BASE_FEATURES], tr[TARGET])
        return np.clip(m.predict(te[BASE_FEATURES]), 0, None)
    if name == "M2_random_forest":
        m = RandomForestRegressor(n_estimators=300, min_samples_leaf=3, n_jobs=2, random_state=SEED)
        m.fit(tr[BASE_FEATURES], tr[TARGET])
        return m.predict(te[BASE_FEATURES])
    feats = BASE_FEATURES + (EXTERNAL_FEATURES if "eksternal" in name else [])
    if name.startswith(("M5", "M6")):  # target rasio terhadap level 7 hari cabang
        m = _xgb(params or {}).fit(tr[feats], tr[TARGET] / tr["level_7d_store"])
        return np.clip(m.predict(te[feats]) * te["level_7d_store"].to_numpy(float), 0, None)
    m = _xgb(params or {}).fit(tr[feats], tr[TARGET])
    return np.clip(m.predict(te[feats]), 0, None)


def _cv_score(df: pd.DataFrame, name: str, test_start, params=None) -> dict:
    scores = []
    for tr_mask, va_mask in folds(df["full_date"], test_start):
        p = fit_predict(name, df[tr_mask], df[va_mask], params)
        scores.append(regression_metrics(df.loc[va_mask, TARGET], p))
    return {k: float(np.mean([s[k] for s in scores])) for k in scores[0]} | {
        "WAPE_std": float(np.std([s["WAPE"] for s in scores]))}


def _register(conn, name, params, feats, tr, te, selected, notes=""):
    return conn.execute(text(
        "INSERT INTO ml.model_registry(experiment, model_name, model_version, train_start, train_end, test_start,"
        " test_end, features, params, is_selected, notes) VALUES ('forecast_hourly', :n, :v, :ts, :te, :vs, :ve,"
        " CAST(:f AS JSONB), CAST(:p AS JSONB), :sel, :notes) RETURNING model_id"),
        {"n": name, "v": pd.Timestamp.now().strftime("%Y%m%d%H%M"), "ts": tr.full_date.min().date(),
         "te": tr.full_date.max().date(), "vs": te.full_date.min().date(), "ve": te.full_date.max().date(),
         "f": json.dumps(feats), "p": json.dumps(params or {}), "sel": selected, "notes": notes}).scalar_one()


@tracked_task("ml_forecast")
def train_forecast(run_id: int) -> dict:
    s = get_settings()
    df = model_frame()
    test_start = df["full_date"].max() - timedelta(days=TEST_DAYS - 1)
    trainval = df[df.full_date < test_start].reset_index(drop=True)
    test = df[df.full_date >= test_start].reset_index(drop=True)
    log.info("Data model: %d baris (%s..%s), train %d, test %d", len(df), df.full_date.min().date(),
             df.full_date.max().date(), len(trainval), len(test))

    # tuning XGBoost (tanpa eksternal) dengan rolling-origin CV: target langsung (M3) & target rasio (M5)
    keys = list(XGB_GRID)
    best_by = {}
    (s.reports_dir / "metrics").mkdir(parents=True, exist_ok=True)
    for base_name in ("M3_xgboost", "M5_xgboost_rasio"):
        grid_rows = []
        for combo in product(*XGB_GRID.values()):
            params = dict(zip(keys, combo))
            sc = _cv_score(trainval, base_name, test_start, params)
            grid_rows.append({"model": base_name, **params, **{f"cv_{k}": v for k, v in sc.items()}})
        grid = pd.DataFrame(grid_rows).sort_values("cv_WAPE")
        best_by[base_name] = {k: (int(v) if k in ("n_estimators", "max_depth", "min_child_weight") else float(v))
                              for k, v in grid.iloc[0][keys].items()}
        grid.to_csv(s.reports_dir / "metrics" / f"tuning_grid_{base_name}.csv", index=False)
    best = best_by["M3_xgboost"]

    names = ["B1_seasonal_naive", "B2_mean_4_minggu", "M1_ridge", "M2_random_forest", "M3_xgboost",
             "M4_xgboost_eksternal", "M5_xgboost_rasio", "M6_xgboost_rasio_eksternal"]
    params_of = {"M3_xgboost": best_by["M3_xgboost"], "M4_xgboost_eksternal": best_by["M3_xgboost"],
                 "M5_xgboost_rasio": best_by["M5_xgboost_rasio"],
                 "M6_xgboost_rasio_eksternal": best_by["M5_xgboost_rasio"]}
    results, preds = [], {}
    for n in names:
        params = params_of.get(n)
        cv = _cv_score(trainval, n, test_start, params)
        p = fit_predict(n, trainval, test, params)
        te = regression_metrics(test[TARGET], p)
        daily = test.assign(p=p).groupby(["store_key", "full_date"])[[TARGET, "p"]].sum()
        td = regression_metrics(daily[TARGET], daily["p"])
        preds[n] = p
        results.append({"model": n, "params": params, **{f"cv_{k}": v for k, v in cv.items()},
                        **{f"test_{k}": v for k, v in te.items()}, **{f"daily_{k}": v for k, v in td.items()}})
    res = pd.DataFrame(results)
    # seleksi berdasarkan CV WAPE (bukan test) untuk menghindari bias seleksi
    selected = res.sort_values("cv_WAPE").iloc[0]["model"]
    res["selected"] = res["model"] == selected
    res.drop(columns="params").to_csv(s.reports_dir / "metrics" / "forecast_comparison.csv", index=False)

    # latih ulang model terpilih pada seluruh data -> prakiraan 7 hari ke depan + rencana staf
    sel_feats = (BASE_FEATURES + EXTERNAL_FEATURES) if "eksternal" in selected else BASE_FEATURES
    ratio = selected.startswith(("M5", "M6"))
    future = _future_frame(df, sel_feats)
    if selected.startswith("B"):
        fut_pred = future["lag_7d"].to_numpy(float) if selected.startswith("B1") else future["mean_4w_same_hour"].to_numpy(float)
        final_model = None
    else:
        p = params_of.get(selected)
        if selected == "M1_ridge":
            final_model = _ridge().fit(df[BASE_FEATURES], df[TARGET])
        elif selected == "M2_random_forest":
            final_model = RandomForestRegressor(n_estimators=300, min_samples_leaf=3, n_jobs=2,
                                                random_state=SEED).fit(df[BASE_FEATURES], df[TARGET])
        elif ratio:
            final_model = _xgb(p).fit(df[sel_feats], df[TARGET] / df["level_7d_store"])
        else:
            final_model = _xgb(p).fit(df[sel_feats], df[TARGET])
        fut_pred = np.clip(final_model.predict(future[sel_feats]) *
                           (future["level_7d_store"].to_numpy(float) if ratio else 1.0), 0, None)
    model_dir = s.reports_dir.parent / "models"
    model_dir.mkdir(exist_ok=True)
    art = model_dir / f"forecast_{selected}.pkl"
    with open(art, "wb") as f:
        pickle.dump({"model": final_model, "features": sel_feats, "params": params_of.get(selected),
                     "target": "quantity/level_7d_store" if ratio else "quantity", "trained_until":
                     str(df.full_date.max().date())}, f)

    eng = get_engine("ml")
    with eng.begin() as c:
        c.execute(text("DELETE FROM ml.model_registry WHERE experiment='forecast_hourly'"))
        c.execute(text("TRUNCATE ml.staffing_plan"))
        ids = {}
        for r in res.itertuples():
            feats = {"B1_seasonal_naive": ["lag_7d"], "B2_mean_4_minggu": ["lag_7d", "lag_14d", "lag_21d", "lag_28d"]
                     }.get(r.model, BASE_FEATURES + (EXTERNAL_FEATURES if "eksternal" in r.model else []))
            mid = _register(c, r.model, r.params, feats, trainval, test, bool(r.selected),
                            "rolling-origin CV 4x14 hari; hold-out 28 hari")
            ids[r.model] = mid
            rows = [{"m": mid, "s": split, "k": k, "v": float(getattr(r, f"{split}_{k}"))}
                    for split in ("cv", "test", "daily") for k in ("MAE", "MSE", "RMSE", "MAPE", "WAPE", "R2", "Bias")]
            c.execute(text("INSERT INTO ml.model_metric VALUES (:m,:s,:k,:v)"), rows)
            bt = pd.DataFrame({"model_id": mid, "forecast_type": "backtest", "store_key": test.store_key,
                               "forecast_date": test.full_date.dt.date, "hour_key": test.hour_key,
                               "actual_qty": test[TARGET], "predicted_qty": np.round(preds[r.model], 2)})
            copy_dataframe(c, bt, "ml.forecast_hourly", list(bt.columns))
        c.execute(text("UPDATE ml.model_registry SET artifact_path=:a WHERE model_id=:m"),
                  {"a": str(art.relative_to(s.reports_dir.parent)), "m": ids[selected]})
        fut = pd.DataFrame({"model_id": ids[selected], "forecast_type": "future", "store_key": future.store_key,
                            "forecast_date": future.full_date.dt.date, "hour_key": future.hour_key,
                            "actual_qty": None, "predicted_qty": np.round(fut_pred, 2)})
        copy_dataframe(c, fut, "ml.forecast_hourly", list(fut.columns))
        staff = pd.DataFrame({"store_key": future.store_key, "plan_date": future.full_date.dt.date,
                              "hour_key": future.hour_key, "predicted_qty": np.round(fut_pred, 2),
                              "recommended_barista": np.maximum(1, np.ceil(fut_pred / BARISTA_CAPACITY)).astype(int)})
        copy_dataframe(c, staff, "ml.staffing_plan", list(staff.columns))
        if final_model is not None and hasattr(final_model, "feature_importances_"):
            imp = pd.DataFrame({"model_id": ids[selected], "feature_name": sel_feats,
                                "importance": final_model.feature_importances_.astype(float)})
            copy_dataframe(c, imp, "ml.feature_importance", list(imp.columns))
            imp.sort_values("importance", ascending=False).to_csv(
                s.reports_dir / "metrics" / "feature_importance.csv", index=False)
        # importance model XGBoost lain (perbandingan dampak fitur eksternal)
        for n in ("M3_xgboost", "M4_xgboost_eksternal", "M5_xgboost_rasio", "M6_xgboost_rasio_eksternal"):
            if n == selected:
                continue
            f_ = BASE_FEATURES + (EXTERNAL_FEATURES if "eksternal" in n else [])
            y_ = trainval[TARGET] / trainval["level_7d_store"] if n.startswith(("M5", "M6")) else trainval[TARGET]
            m_ = _xgb(params_of[n]).fit(trainval[f_], y_)
            imp = pd.DataFrame({"model_id": ids[n], "feature_name": f_, "importance": m_.feature_importances_.astype(float)})
            copy_dataframe(c, imp, "ml.feature_importance", list(imp.columns))
    record_lineage(run_id, "mart.hourly_store+dw.dim_date+dw.fact_weather_daily", "ml.forecast_hourly/ml.staffing_plan",
                   f"feature engineering + {selected}", len(test) + len(future))
    sel = res[res.selected].iloc[0]
    return {"rows_in": len(df), "rows_out": len(future),
            "message": f"terpilih {selected}: CV WAPE {sel.cv_WAPE:.2f}%, test WAPE {sel.test_WAPE:.2f}%, "
                       f"test MAE {sel.test_MAE:.2f}, R2 {sel.test_R2:.3f}"}


def _future_frame(df: pd.DataFrame, feats: list[str]) -> pd.DataFrame:
    """Baris 7 hari setelah data terakhir; fitur lag diambil dari histori (semua lag >= 7 hari)."""
    from .features import add_features, load_hourly_panel

    panel = load_hourly_panel()
    last = panel.full_date.max()
    ext = []
    for d in pd.date_range(last + timedelta(days=1), periods=7, freq="D"):
        for sk, sc in panel[["store_key", "store_code"]].drop_duplicates().itertuples(index=False):
            for h in sorted(panel.hour_key.unique()):
                ext.append({"full_date": d, "hour_key": h, "store_key": sk, "store_code": sc, "quantity": np.nan,
                            "transactions": np.nan, "revenue_idr": np.nan, "day_of_week": d.dayofweek + 1,
                            "is_weekend": d.dayofweek >= 5, "day_of_month": d.day,
                            "is_payday_window": d.day >= 25 or d.day <= 2,
                            "is_holiday": False, "is_cuti_bersama": False, "is_ramadan": False,
                            "precipitation_mm": np.nan, "temp_max_c": np.nan, "is_rainy_day": False})
    full = pd.concat([panel, pd.DataFrame(ext)], ignore_index=True)
    full = full.sort_values(["store_key", "hour_key", "full_date"]).reset_index(drop=True)
    f = add_features(full)
    return f[f.full_date > last].reset_index(drop=True)
