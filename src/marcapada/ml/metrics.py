"""Metrik evaluasi regresi/forecasting."""
from __future__ import annotations

import numpy as np


def regression_metrics(y, p) -> dict:
    y = np.asarray(y, dtype=float)
    p = np.asarray(p, dtype=float)
    err = p - y
    mae = float(np.mean(np.abs(err)))
    mse = float(np.mean(err ** 2))
    nz = y > 0
    mape = float(np.mean(np.abs(err[nz]) / y[nz]) * 100) if nz.any() else float("nan")
    wape = float(np.sum(np.abs(err)) / np.sum(np.abs(y)) * 100) if np.sum(y) else float("nan")
    ss_res = float(np.sum(err ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot else float("nan")
    return {"MAE": mae, "MSE": mse, "RMSE": float(np.sqrt(mse)), "MAPE": mape, "WAPE": wape,
            "R2": float(r2), "Bias": float(np.mean(err))}
