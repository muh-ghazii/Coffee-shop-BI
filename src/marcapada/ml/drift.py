"""Data drift & model drift.

Data drift : PSI (Population Stability Index) + uji Kolmogorov-Smirnov antara
             jendela referensi (data latih) dan jendela terkini (hold-out 28 hari).
             PSI < 0,10 STABIL; 0,10-0,25 WASPADA; > 0,25 DRIFT.
Model drift: WAPE mingguan model terpilih pada periode hold-out dibanding WAPE CV.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp
from sqlalchemy import text

from ..config import get_settings
from ..db import copy_dataframe, get_engine, read_sql
from ..ops import tracked_task
from .features import model_frame
from .forecast import TEST_DAYS


def psi(ref: np.ndarray, cur: np.ndarray, bins: int = 10) -> float:
    ref, cur = np.asarray(ref, float), np.asarray(cur, float)
    edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return 0.0
    edges[0], edges[-1] = -np.inf, np.inf
    r = np.histogram(ref, edges)[0] / len(ref)
    c = np.histogram(cur, edges)[0] / len(cur)
    r, c = np.clip(r, 1e-4, None), np.clip(c, 1e-4, None)
    return float(np.sum((c - r) * np.log(c / r)))


def status(p: float) -> str:
    return "STABIL" if p < 0.10 else "WASPADA" if p <= 0.25 else "DRIFT"


@tracked_task("ml_drift")
def run_drift(run_id: int) -> dict:
    s = get_settings()
    df = model_frame()
    cut = df.full_date.max() - pd.Timedelta(days=TEST_DAYS - 1)
    ref, cur = df[df.full_date < cut], df[df.full_date >= cut]
    # jendela tambahan: bulan awal (Feb) vs bulan akhir (Jun) untuk melihat pergeseran jangka panjang
    feb, jun = df[df.full_date.dt.month == 2], df[df.full_date.dt.month == 6]
    feats = ["quantity", "lag_7d", "mean_4w_same_hour", "level_7d_store", "temp_max_c", "precipitation_mm"]
    rows = []
    for (rn, rdf), (cn, cdf) in (((f"latih {ref.full_date.min():%d-%m}..{ref.full_date.max():%d-%m}", ref),
                                  (f"hold-out {cur.full_date.min():%d-%m}..{cur.full_date.max():%d-%m}", cur)),
                                 (("Februari", feb), ("Juni", jun))):
        if rdf.empty or cdf.empty:
            continue
        for f in feats:
            p = psi(rdf[f], cdf[f])
            ks = ks_2samp(rdf[f], cdf[f])
            rows.append({"reference_window": rn, "current_window": cn, "feature_name": f, "psi": p,
                         "ks_statistic": float(ks.statistic), "ks_pvalue": float(ks.pvalue), "drift_status": status(p)})
    rep = pd.DataFrame(rows)
    # model drift: WAPE mingguan model terpilih
    bt = read_sql("SELECT forecast_date, actual_qty, predicted_qty FROM mart.forecast_vs_actual "
                  "WHERE forecast_type='backtest'", role="ml")
    cvw = read_sql("SELECT metric_value FROM ml.model_metric m JOIN ml.model_registry r USING (model_id) "
                   "WHERE r.is_selected AND split_name='cv' AND metric_name='WAPE'", role="ml")
    weekly = pd.DataFrame()
    if not bt.empty:
        bt["week"] = pd.to_datetime(bt.forecast_date).dt.isocalendar().week
        bt["abs_err"] = (bt.predicted_qty - bt.actual_qty).abs()
        weekly = bt.groupby("week").agg(abs_err=("abs_err", "sum"), actual=("actual_qty", "sum"),
                                        predicted=("predicted_qty", "sum"), mulai=("forecast_date", "min"),
                                        selesai=("forecast_date", "max")).reset_index()
        weekly["WAPE"] = weekly.abs_err / weekly.actual * 100
        weekly["cv_WAPE"] = float(cvw.iloc[0, 0]) if not cvw.empty else np.nan
        weekly["degradasi_pct_poin"] = weekly["WAPE"] - weekly["cv_WAPE"]
        weekly.to_csv(s.reports_dir / "metrics" / "model_drift_weekly.csv", index=False)
    rep.to_csv(s.reports_dir / "metrics" / "data_drift.csv", index=False)
    with get_engine("ml").begin() as c:
        c.execute(text("TRUNCATE ml.drift_report"))
        copy_dataframe(c, rep, "ml.drift_report", list(rep.columns))
    n_drift = int((rep.drift_status == "DRIFT").sum())
    return {"rows_out": len(rep), "message": f"{len(rep)} uji drift, DRIFT={n_drift}, "
                                             f"WASPADA={int((rep.drift_status == 'WASPADA').sum())}"}
