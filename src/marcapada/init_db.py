"""Inisialisasi database: buat database, role (RBAC), skema, tabel, dimensi statis, kamus data."""
from __future__ import annotations

import logging

import pandas as pd
from sqlalchemy import create_engine, text

from .config import PROJECT_ROOT, get_settings
from .db import copy_dataframe, reset_engines
from .load_dw import day_part

log = logging.getLogger("marcapada.init_db")
SQL_FILES = ["01_ops.sql", "02_stg.sql", "03_dw.sql", "04_ml.sql", "05_mart.sql"]

DICTIONARY = [
    ("dw", "fact_sales", "transaction_id", "BIGINT", "Nomor transaksi POS (degenerate dimension)", "Manajer Operasional"),
    ("dw", "fact_sales", "date_key", "INTEGER", "FK ke dim_date (yyyymmdd)", "Tim Data"),
    ("dw", "fact_sales", "time_key", "INTEGER", "FK ke dim_time (HHMM)", "Tim Data"),
    ("dw", "fact_sales", "hour_key", "SMALLINT", "FK ke dim_hour (0-23)", "Tim Data"),
    ("dw", "fact_sales", "store_key", "INTEGER", "FK surrogate ke dim_store", "Tim Data"),
    ("dw", "fact_sales", "product_key", "INTEGER", "FK surrogate ke dim_product", "Tim Data"),
    ("dw", "fact_sales", "quantity", "INTEGER", "Jumlah unit terjual pada baris transaksi", "Manajer Cabang"),
    ("dw", "fact_sales", "unit_price_idr", "NUMERIC", "Harga satuan dalam Rupiah (TR-09)", "Pemilik Usaha"),
    ("dw", "fact_sales", "revenue_idr", "NUMERIC", "quantity x unit_price_idr (Rupiah)", "Pemilik Usaha"),
    ("dw", "fact_sales", "file_id", "BIGINT", "Lineage: berkas sumber di ops.file_manifest", "Tim Data"),
    ("dw", "dim_store", "store_code", "TEXT", "Kode cabang MCP-BJM/MCP-BJB/MCP-KTB", "Manajer Operasional"),
    ("dw", "dim_store", "city", "TEXT", "Kota cabang di Kalimantan Selatan", "Manajer Operasional"),
    ("dw", "dim_product", "product_group", "TEXT", "Minuman/Makanan/Ritel/Add-on", "Manajer Produk"),
    ("dw", "dim_product", "standard_price_idr", "NUMERIC", "Harga paling sering (modus) dalam Rupiah", "Pemilik Usaha"),
    ("dw", "dim_date", "is_holiday", "BOOLEAN", "Libur nasional Indonesia (python-holidays ID)", "Tim Data"),
    ("dw", "dim_date", "is_cuti_bersama", "BOOLEAN", "Cuti bersama SKB 3 Menteri", "Tim Data"),
    ("dw", "dim_date", "is_ramadan", "BOOLEAN", "Periode Ramadan 1444 H", "Tim Data"),
    ("dw", "dim_date", "is_payday_window", "BOOLEAN", "Tanggal 25 s.d. 2 (periode gajian)", "Tim Data"),
    ("dw", "fact_weather_daily", "precipitation_mm", "NUMERIC", "Curah hujan harian (Open-Meteo)", "Tim Data"),
    ("dw", "fact_hourly_store_sales", "transactions", "INTEGER", "Jumlah transaksi per cabang per jam", "Manajer Cabang"),
    ("ml", "forecast_hourly", "predicted_qty", "NUMERIC", "Prakiraan unit terjual per cabang per jam", "Manajer Cabang"),
    ("ml", "staffing_plan", "recommended_barista", "SMALLINT", "Rekomendasi jumlah barista per jam", "Manajer Cabang"),
]


def init_database(reset: bool = False) -> None:
    s = get_settings()
    base = s.dsn("admin").rsplit("/", 1)[0]
    server = create_engine(base + "/postgres", isolation_level="AUTOCOMMIT")
    with server.connect() as c:
        if not c.execute(text("SELECT 1 FROM pg_database WHERE datname=:d"), {"d": s.db_name}).first():
            c.execute(text(f'CREATE DATABASE "{s.db_name}"'))
            log.info("Database %s dibuat", s.db_name)
        for user, pwd in ((s.etl_user, s.etl_password), (s.ml_user, s.ml_password), (s.bi_user, s.bi_password)):
            exists = c.execute(text("SELECT 1 FROM pg_roles WHERE rolname=:u"), {"u": user}).first()
            verb = "ALTER" if exists else "CREATE"
            c.execute(text(f"{verb} ROLE \"{user}\" WITH LOGIN PASSWORD :p"), {"p": pwd})
    server.dispose()
    eng = create_engine(base + f"/{s.db_name}")
    with eng.begin() as c:
        if reset:
            c.execute(text("DROP SCHEMA IF EXISTS mart, ml, dw, stg, ops CASCADE"))
            log.warning("Skema lama dihapus (reset)")
        for f in SQL_FILES:
            c.exec_driver_sql((PROJECT_ROOT / "sql" / f).read_text(encoding="utf-8"))
            log.info("SQL %s dijalankan", f)
        grants = (PROJECT_ROOT / "sql" / "06_grants.sql").read_text(encoding="utf-8").format(
            etl_user=s.etl_user, ml_user=s.ml_user, bi_reader=s.bi_user)
        c.exec_driver_sql(grants)
        c.execute(text(f'GRANT CONNECT, TEMP ON DATABASE "{s.db_name}" TO "{s.etl_user}", "{s.ml_user}", "{s.bi_user}"'))
        # dimensi statis
        if not c.execute(text("SELECT 1 FROM dw.dim_time LIMIT 1")).first():
            t = pd.DataFrame([(h * 100 + m, f"{h:02d}:{m:02d}:00", h, m, day_part(h))
                              for h in range(24) for m in range(60)],
                             columns=["time_key", "time_of_day", "hour_of_day", "minute_of_hour", "day_part"])
            copy_dataframe(c, t, "dw.dim_time", list(t.columns))
            hr = pd.DataFrame([(h, f"{h:02d}:00-{h:02d}:59", day_part(h), 7 <= h <= 10) for h in range(24)],
                              columns=["hour_key", "hour_label", "day_part", "is_peak_hour"])
            copy_dataframe(c, hr, "dw.dim_hour", list(hr.columns))
        c.execute(text("TRUNCATE ops.data_dictionary"))
        c.execute(text("INSERT INTO ops.data_dictionary VALUES (:a,:b,:c,:d,:e,:f)"),
                  [dict(zip("abcdef", r)) for r in DICTIONARY])
    eng.dispose()
    reset_engines()
    log.info("Inisialisasi database selesai")


def apply_grants() -> None:
    """Terapkan ulang RBAC (dipakai setelah restore: pg_restore -n tidak membawa ACL objek SCHEMA)."""
    s = get_settings()
    eng = create_engine(s.dsn("admin"))
    with eng.begin() as c:
        grants = (PROJECT_ROOT / "sql" / "06_grants.sql").read_text(encoding="utf-8").format(
            etl_user=s.etl_user, ml_user=s.ml_user, bi_reader=s.bi_user)
        c.exec_driver_sql(grants)
    eng.dispose()
