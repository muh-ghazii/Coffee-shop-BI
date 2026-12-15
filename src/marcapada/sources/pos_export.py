"""Simulasi ekspor harian sistem POS (kasir) tiap cabang ke landing zone.

Sistem kasir Marcapada mengekspor transaksi setiap malam sebagai satu berkas CSV
per cabang per hari: data/landing/pos/POS_<KODE>_<YYYYMMDD>.csv. Modul ini
memecah ekspor histori POS (data/source/pos_marcapada_2023H1.csv) menjadi berkas-berkas
harian tersebut TANPA mengubah isi baris, sehingga pola kedatangan data harian
(velocity) dapat diuji. Gabungan seluruh berkas == berkas histori
(diverifikasi oleh verify_split()).
"""
from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from ..config import get_settings
from ..standardize import STORE_CODE_BY_SRC

log = logging.getLogger("marcapada.pos_export")
EXPECTED_COLUMNS = ["transaction_id", "transaction_date", "transaction_time", "transaction_qty",
                    "store_id", "store_location", "product_id", "unit_price", "product_category",
                    "product_type", "product_detail"]


def _read_source() -> pd.DataFrame:
    s = get_settings()
    df = pd.read_csv(s.source_csv, dtype=str, keep_default_na=False)
    if list(df.columns) != EXPECTED_COLUMNS:
        raise ValueError(f"Kolom sumber tidak sesuai: {list(df.columns)}")
    df["_date"] = pd.to_datetime(df["transaction_date"], format="%Y-%m-%d").dt.date
    return df


def export_daily(start: date, end: date, overwrite: bool = False) -> list[Path]:
    """Tulis berkas POS harian untuk rentang tanggal [start, end]."""
    s = get_settings()
    out_dir = s.landing_dir / "pos"
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = s.landing_dir / "_archive"
    df = _read_source()
    df = df[(df["_date"] >= start) & (df["_date"] <= end)]
    written: list[Path] = []
    for (d, sid), part in df.groupby(["_date", "store_id"], sort=True):
        code = STORE_CODE_BY_SRC[int(sid)]
        fname = f"POS_{code}_{d:%Y%m%d}.csv"
        target = out_dir / fname
        if (target.exists() or (archive / fname).exists()) and not overwrite:
            continue
        part[EXPECTED_COLUMNS].to_csv(target, index=False)
        written.append(target)
    log.info("Ekspor POS: %d berkas baru (%s s.d. %s) ke %s", len(written), start, end, out_dir)
    return written


def verify_split() -> dict:
    """Bukti bahwa pemecahan harian tidak menambah/mengurangi/mengubah baris."""
    s = get_settings()
    files = sorted((s.landing_dir / "pos").glob("POS_*.csv")) + sorted((s.landing_dir / "_archive").glob("POS_*.csv"))
    parts = pd.concat([pd.read_csv(f, dtype=str, keep_default_na=False) for f in files], ignore_index=True)
    src = pd.read_csv(s.source_csv, dtype=str, keep_default_na=False)
    key = lambda d: hashlib.sha256(
        d.sort_values("transaction_id", key=lambda x: x.astype(int)).to_csv(index=False).encode()).hexdigest()
    return {"files": len(files), "rows_parts": len(parts), "rows_source": len(src),
            "identical": key(parts) == key(src) if len(parts) == len(src) else False,
            "checked_at": datetime.now().isoformat(timespec="seconds")}
