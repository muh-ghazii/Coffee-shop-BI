"""Inferensi model prakiraan terpilih untuk input pengguna (dipakai dashboard, tab Simulasi).

Alur:
1. Muat artefak model terpilih (models/forecast_<model>.pkl) yang ditulis forecast.train_forecast.
2. Bangun fitur untuk horizon 7 hari setelah data terakhir dengan fungsi yang SAMA dengan
   pelatihan (features.add_features), sehingga tidak ada perbedaan perlakuan fitur antara
   pelatihan dan inferensi (training-serving skew).
3. Terapkan skenario pengguna, lalu jalankan model.predict().

Skenario "perubahan permintaan (%)" menskalakan semua fitur yang berasal dari histori
penjualan (lag_7d..lag_28d, mean_4w_same_hour, level_7d_store). Artinya: "bagaimana prakiraan
jika tingkat penjualan cabang beberapa minggu terakhir X% lebih tinggi/rendah" (misalnya
karena promosi atau penurunan musiman). Fitur kalender tidak diubah.

Hanya membaca dari mart.hourly_store, dw.dim_date, dw.dim_store sehingga cukup memakai role
baca-saja `bi` (dashboard). Fitur cuaca tidak dimuat karena model terpilih (M5) tidak memakainya.
"""
from __future__ import annotations

import pickle
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..db import read_sql
from .features import EXTERNAL_FEATURES, OPEN_HOURS, TARGET, add_features

HORIZON_DAYS = 7  # semua lag >= 7 hari -> prakiraan valid paling jauh 7 hari setelah data terakhir
HISTORY_FEATURES = ["lag_7d", "lag_14d", "lag_21d", "lag_28d", "mean_4w_same_hour", "level_7d_store"]
BARISTA_CAPACITY = 25  # sama dengan forecast.BARISTA_CAPACITY (asumsi unit per barista per jam)


def load_artifact(path: str | Path) -> dict:
    """Artefak: {"model", "features", "params", "target", "trained_until"}."""
    with open(path, "rb") as f:
        art = pickle.load(f)
    if any(c in EXTERNAL_FEATURES for c in art["features"]):
        raise ValueError("Model memakai fitur eksternal (cuaca/libur) yang tidak tersedia untuk prakiraan ke depan.")
    return art


def load_panel(role: str = "bi") -> pd.DataFrame:
    """Panel cabang x tanggal x jam operasional (jam tanpa transaksi = 0), tanpa fitur cuaca."""
    h = read_sql("SELECT full_date, hour_key, store_key, store_code, quantity FROM mart.hourly_store", role=role)
    cal = read_sql("SELECT full_date, day_of_week, is_weekend, day_of_month, is_payday_window, is_holiday, "
                   "is_cuti_bersama, is_ramadan FROM dw.dim_date", role=role)
    stores = read_sql("SELECT store_key, store_code, store_name FROM dw.dim_store", role=role)
    h["full_date"] = pd.to_datetime(h["full_date"])
    cal["full_date"] = pd.to_datetime(cal["full_date"])
    dates = pd.date_range(h.full_date.min(), h.full_date.max(), freq="D")
    grid = pd.MultiIndex.from_product([dates, OPEN_HOURS, stores.store_key], names=["full_date", "hour_key", "store_key"])
    panel = h.set_index(["full_date", "hour_key", "store_key"])[["quantity"]].reindex(grid, fill_value=0).reset_index()
    panel = panel.merge(stores, on="store_key").merge(cal, on="full_date", how="left")
    for c in ("precipitation_mm", "temp_max_c", "is_rainy_day"):
        panel[c] = np.nan
    return panel


def future_features(panel: pd.DataFrame) -> pd.DataFrame:
    """Fitur untuk HORIZON_DAYS hari setelah data terakhir (logika sama dengan forecast._future_frame)."""
    last = panel.full_date.max()
    names = panel[["store_key", "store_code", "store_name"]].drop_duplicates()
    ext = []
    for d in pd.date_range(last + timedelta(days=1), periods=HORIZON_DAYS, freq="D"):
        for sk, sc, sn in names.itertuples(index=False):
            for h in OPEN_HOURS:
                ext.append({"full_date": d, "hour_key": h, "store_key": sk, "store_code": sc, "store_name": sn,
                            TARGET: np.nan, "day_of_week": d.dayofweek + 1, "is_weekend": d.dayofweek >= 5,
                            "day_of_month": d.day, "is_payday_window": d.day >= 25 or d.day <= 2,
                            "is_holiday": False, "is_cuti_bersama": False, "is_ramadan": False,
                            "precipitation_mm": np.nan, "temp_max_c": np.nan, "is_rainy_day": False})
    full = pd.concat([panel, pd.DataFrame(ext)], ignore_index=True)
    full = full.sort_values(["store_key", "hour_key", "full_date"]).reset_index(drop=True)
    f = add_features(full)
    return f[f.full_date > last].reset_index(drop=True)


def predict(art: dict, rows: pd.DataFrame, demand_change_pct: float = 0.0,
            capacity: int = BARISTA_CAPACITY) -> pd.DataFrame:
    """Jalankan model pada baris fitur `rows` dengan skenario perubahan permintaan.

    Mengembalikan kolom: hour_key, prediksi_unit, baseline_unit (B2: rata-rata 4 minggu jam yang sama),
    barista (= max(1, ceil(prediksi / kapasitas))), dan nilai fitur yang masuk ke model.
    """
    if capacity <= 0:
        raise ValueError("Kapasitas barista harus lebih dari 0.")
    x = rows.copy()
    factor = 1.0 + demand_change_pct / 100.0
    if factor <= 0:
        raise ValueError("Perubahan permintaan harus lebih besar dari -100%.")
    for c in HISTORY_FEATURES:
        x[c] = x[c].astype(float) * factor
    x["level_7d_store_hour_share"] = x["mean_4w_same_hour"] / x["level_7d_store"]
    feats = art["features"]
    raw = art["model"].predict(x[feats])
    ratio = str(art.get("target", "")).startswith("quantity/")
    pred = np.clip(raw * (x["level_7d_store"].to_numpy(float) if ratio else 1.0), 0, None)
    out = x[["full_date", "store_name", "hour_key"] + feats].copy()
    out.insert(3, "prediksi_unit", np.round(pred, 2))
    out.insert(4, "baseline_unit", np.round(x["mean_4w_same_hour"].to_numpy(float), 2))
    out.insert(5, "barista", np.maximum(1, np.ceil(pred / capacity)).astype(int))
    if ratio:
        out.insert(6, "rasio_model", np.round(raw, 4))
    return out
