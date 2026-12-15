"""Feature preparation untuk prakiraan permintaan per cabang per jam.

Sumber: mart.hourly_store + dw.dim_date + dw.fact_weather_daily (hasil pipeline DWH),
BUKAN berkas mentah. Panel dilengkapi: setiap cabang x tanggal x jam operasional
(06-20) -> jam tanpa transaksi diisi 0 (missing value handling yang benar untuk
data hitungan).

Semua fitur lag berjarak >= 7 hari, sehingga prakiraan sampai 7 hari ke depan
tidak memakai informasi yang belum tersedia (mencegah data leakage).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..db import read_sql

OPEN_HOURS = list(range(6, 21))
BASE_FEATURES = ["hour", "day_of_week", "is_weekend", "day_of_month", "is_payday_window", "store_bjm",
                 "store_bjb", "store_ktb", "days_since_start",
                 "lag_7d", "lag_14d", "lag_21d", "lag_28d", "mean_4w_same_hour", "level_7d_store",
                 "level_7d_store_hour_share"]
EXTERNAL_FEATURES = ["is_holiday", "is_cuti_bersama", "is_ramadan", "precipitation_mm", "temp_max_c",
                     "is_rainy_day"]
TARGET = "quantity"


def load_hourly_panel(role: str = "ml") -> pd.DataFrame:
    h = read_sql("SELECT full_date, hour_key, store_key, store_code, quantity, transactions, revenue_idr "
                 "FROM mart.hourly_store", role=role)
    cal = read_sql("SELECT full_date, day_of_week, is_weekend, day_of_month, is_payday_window, is_holiday, "
                   "is_cuti_bersama, is_ramadan FROM dw.dim_date", role=role)
    w = read_sql("SELECT d.full_date, w.store_key, w.precipitation_mm, w.temp_max_c, w.is_rainy_day "
                 "FROM dw.fact_weather_daily w JOIN dw.dim_date d USING (date_key)", role=role)
    stores = read_sql("SELECT store_key, store_code FROM dw.dim_store", role=role)
    h["full_date"] = pd.to_datetime(h["full_date"])
    dates = pd.date_range(h.full_date.min(), h.full_date.max(), freq="D")
    grid = pd.MultiIndex.from_product([dates, OPEN_HOURS, stores.store_key], names=["full_date", "hour_key", "store_key"])
    panel = (h.set_index(["full_date", "hour_key", "store_key"])[["quantity", "transactions", "revenue_idr"]]
             .reindex(grid, fill_value=0).reset_index())
    panel = panel.merge(stores, on="store_key")
    cal["full_date"] = pd.to_datetime(cal["full_date"])
    w["full_date"] = pd.to_datetime(w["full_date"])
    panel = panel.merge(cal, on="full_date", how="left").merge(w, on=["full_date", "store_key"], how="left")
    return panel.sort_values(["store_key", "hour_key", "full_date"]).reset_index(drop=True)


def add_features(panel: pd.DataFrame) -> pd.DataFrame:
    df = panel.copy()
    df["hour"] = df["hour_key"]
    for code in ("BJM", "BJB", "KTB"):
        df[f"store_{code.lower()}"] = (df["store_code"] == f"MCP-{code}").astype(int)
    df["days_since_start"] = (df["full_date"] - df["full_date"].min()).dt.days
    g = df.groupby(["store_key", "hour_key"])[TARGET]
    for k in (7, 14, 21, 28):
        df[f"lag_{k}d"] = g.shift(k)  # baris diurutkan per (store, hour, tanggal) -> shift k = k hari
    df["mean_4w_same_hour"] = df[["lag_7d", "lag_14d", "lag_21d", "lag_28d"]].mean(axis=1)
    # level penjualan harian cabang 7 hari (berakhir 7 hari sebelum target) -> menangkap tren
    daily = df.groupby(["store_key", "full_date"])[TARGET].sum().rename("daily_qty").reset_index()
    daily = daily.sort_values(["store_key", "full_date"])
    daily["level_7d_store"] = daily.groupby("store_key")["daily_qty"].transform(
        lambda s: s.shift(7).rolling(7, min_periods=7).mean())
    df = df.merge(daily[["store_key", "full_date", "level_7d_store"]], on=["store_key", "full_date"], how="left")
    df["level_7d_store_hour_share"] = df["mean_4w_same_hour"] / df["level_7d_store"]
    for c in ("is_weekend", "is_payday_window", "is_holiday", "is_cuti_bersama", "is_ramadan", "is_rainy_day"):
        df[c] = df[c].fillna(False).astype(int)
    df["precipitation_mm"] = df["precipitation_mm"].astype(float).fillna(0.0)
    df["temp_max_c"] = df["temp_max_c"].astype(float)
    df["temp_max_c"] = df["temp_max_c"].fillna(df["temp_max_c"].median())
    return df.sort_values(["full_date", "store_key", "hour_key"]).reset_index(drop=True)


def model_frame() -> pd.DataFrame:
    df = add_features(load_hourly_panel())
    return df.dropna(subset=["lag_28d", "level_7d_store"]).reset_index(drop=True)
