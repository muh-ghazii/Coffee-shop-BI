"""Load: silver -> staging -> Data Warehouse (galaxy schema).

* staging di-TRUNCATE lalu diisi COPY (cepat)
* dimensi: upsert (SCD Tipe 1)
* fakta  : INSERT ... ON CONFLICT (transaction_id) DO NOTHING -> idempoten
* agregat: hapus & bangun ulang hanya untuk tanggal yang terdampak (incremental)
* seluruh load fakta + agregat dalam SATU transaksi; rekonsiliasi gagal -> ROLLBACK
"""
from __future__ import annotations

import logging
from datetime import date

import pandas as pd
from sqlalchemy import text

from .config import get_settings
from .db import copy_dataframe, get_engine
from .lake import get_lake, read_parquet
from .ops import record_lineage, tracked_task
from .transform import load_state, save_state, silver_sales

log = logging.getLogger("marcapada.load")

STG_COLS = ["transaction_id", "business_date", "transaction_time", "hour_of_day", "store_id_src",
            "product_id_src", "product_category", "product_type", "product_detail", "product_size",
            "product_group", "quantity", "unit_price_src", "unit_price_idr", "revenue_idr",
            "price_changed_flag", "file_id", "run_id"]
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September",
         "Oktober", "November", "Desember"]
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]


def _fault_hook(point: str) -> None:
    """Titik injeksi kegagalan untuk uji ketahanan (aktif hanya bila MARCAPADA_FAULT=<point>)."""
    import os
    if os.environ.get("MARCAPADA_FAULT") == point:
        raise RuntimeError(f"[FAULT INJECTION] kegagalan disimulasikan pada titik '{point}'")


def day_part(h: int) -> str:
    return "Pagi" if 5 <= h <= 10 else "Siang" if 11 <= h <= 14 else "Sore" if 15 <= h <= 17 else "Malam"


@tracked_task("load_staging")
def load_staging(run_id: int) -> dict:
    st = load_state(run_id, "transform")
    keys = st.get("silver_keys", [])
    eng = get_engine()
    with eng.begin() as c:
        c.execute(text("TRUNCATE stg.sales_batch, stg.weather_batch"))
        n = 0
        if keys:
            df = silver_sales(keys)
            df["run_id"] = run_id
            n = copy_dataframe(c, df, "stg.sales_batch", STG_COLS)
        lake = get_lake()
        nw = 0
        if lake.exists("silver/weather/weather_daily.parquet"):
            w = read_parquet(["silver/weather/weather_daily.parquet"])
            nw = copy_dataframe(c, w, "stg.weather_batch", list(w.columns))
    if n:
        record_lineage(run_id, "silver/sales", "stg.sales_batch", "COPY", n)
    return {"rows_in": n, "rows_out": n, "skipped": n == 0 and nw == 0,
            "message": f"stg.sales_batch={n}, stg.weather_batch={nw}"}


def build_dim_date(years: list[int]) -> pd.DataFrame:
    lake = get_lake()
    hol = read_parquet(["silver/calendar/national_holidays.parquet"]) if lake.exists(
        "silver/calendar/national_holidays.parquet") else pd.DataFrame(columns=["date", "name"])
    cuti = read_parquet(["silver/calendar/cuti_bersama.parquet"]) if lake.exists(
        "silver/calendar/cuti_bersama.parquet") else pd.DataFrame(columns=["date", "name"])
    ram = read_parquet(["silver/calendar/ramadan.parquet"]) if lake.exists(
        "silver/calendar/ramadan.parquet") else pd.DataFrame(columns=["start_date", "end_date"])
    dates = pd.date_range(f"{min(years)}-01-01", f"{max(years)}-12-31", freq="D")
    d = pd.DataFrame({"full_date": dates})
    d["date_key"] = d.full_date.dt.strftime("%Y%m%d").astype(int)
    d["day_of_month"] = d.full_date.dt.day
    d["month_num"] = d.full_date.dt.month
    d["month_name_id"] = d.month_num.map(lambda m: BULAN[m - 1])
    d["quarter_num"] = d.full_date.dt.quarter
    d["year_num"] = d.full_date.dt.year
    d["iso_week"] = d.full_date.dt.isocalendar().week.astype(int)
    d["day_of_week"] = d.full_date.dt.dayofweek + 1
    d["day_name_id"] = d.day_of_week.map(lambda x: HARI[x - 1])
    d["is_weekend"] = d.day_of_week >= 6
    hmap = dict(zip(pd.to_datetime(hol["date"]), hol["name"]))
    d["holiday_name"] = d.full_date.map(hmap)
    d["is_holiday"] = d.holiday_name.notna()
    d["is_cuti_bersama"] = d.full_date.isin(pd.to_datetime(cuti["date"]))
    d["is_ramadan"] = False
    for r in ram.itertuples():
        d.loc[(d.full_date >= pd.Timestamp(r.start_date)) & (d.full_date <= pd.Timestamp(r.end_date)), "is_ramadan"] = True
    d["is_payday_window"] = (d.day_of_month >= 25) | (d.day_of_month <= 2)
    d["full_date"] = d.full_date.dt.date
    return d


@tracked_task("load_dimensions")
def load_dimensions(run_id: int) -> dict:
    s = get_settings()
    eng = get_engine()
    with eng.begin() as c:
        years = [r[0] for r in c.execute(text(
            "SELECT DISTINCT EXTRACT(YEAR FROM business_date)::int FROM stg.sales_batch"))] or [2023]
        dd = build_dim_date(years)
        c.execute(text("CREATE TEMP TABLE tmp_date (LIKE dw.dim_date) ON COMMIT DROP"))
        copy_dataframe(c, dd, "tmp_date", list(dd.columns))
        c.execute(text("""
            INSERT INTO dw.dim_date SELECT * FROM tmp_date
            ON CONFLICT (date_key) DO UPDATE SET is_holiday=EXCLUDED.is_holiday,
              holiday_name=EXCLUDED.holiday_name, is_cuti_bersama=EXCLUDED.is_cuti_bersama,
              is_ramadan=EXCLUDED.is_ramadan, is_payday_window=EXCLUDED.is_payday_window"""))
        # dim_store dari master cabang (sumber internal Excel) - SCD Tipe 1
        sm = pd.read_excel(s.reference_dir / "store_master.xlsx")
        for r in sm.itertuples():
            c.execute(text("""
                INSERT INTO dw.dim_store(store_id_src, store_code, store_name, city, province, latitude, longitude,
                                         open_time, close_time, timezone, source_location)
                VALUES (:sid,:code,:name,:city,:prov,:lat,:lon,:ot,:ct,:tz,:src)
                ON CONFLICT (store_id_src) DO UPDATE SET store_code=EXCLUDED.store_code, store_name=EXCLUDED.store_name,
                  city=EXCLUDED.city, province=EXCLUDED.province, latitude=EXCLUDED.latitude,
                  longitude=EXCLUDED.longitude, open_time=EXCLUDED.open_time, close_time=EXCLUDED.close_time,
                  source_location=EXCLUDED.source_location, updated_at=now()"""),
                {"sid": int(r.store_id_src), "code": r.store_code, "name": r.store_name, "city": r.city,
                 "prov": r.province, "lat": float(r.latitude), "lon": float(r.longitude), "ot": str(r.open_time),
                 "ct": str(r.close_time), "tz": s.timezone, "src": r.source_location})
        # dim_product - SCD Tipe 1 (atribut terbaru menimpa)
        res = c.execute(text("""
            INSERT INTO dw.dim_product(product_id_src, product_name, product_type, product_category, product_group,
                                       product_size, first_sold_date, last_sold_date)
            SELECT product_id_src, max(product_detail), max(product_type), max(product_category), max(product_group),
                   max(product_size), min(business_date), max(business_date)
            FROM stg.sales_batch GROUP BY product_id_src
            ON CONFLICT (product_id_src) DO UPDATE SET product_name=EXCLUDED.product_name,
              product_type=EXCLUDED.product_type, product_category=EXCLUDED.product_category,
              product_group=EXCLUDED.product_group, product_size=EXCLUDED.product_size,
              first_sold_date=LEAST(dw.dim_product.first_sold_date, EXCLUDED.first_sold_date),
              last_sold_date=GREATEST(dw.dim_product.last_sold_date, EXCLUDED.last_sold_date), updated_at=now()"""))
        n_prod = res.rowcount
    return {"rows_out": len(dd) + len(sm) + n_prod,
            "message": f"dim_date={len(dd)} hari, dim_store={len(sm)}, dim_product upsert={n_prod}"}


@tracked_task("load_facts")
def load_facts(run_id: int) -> dict:
    eng = get_engine()
    with eng.begin() as c:  # SATU transaksi -> atomik
        stg_rows = c.execute(text("SELECT count(*) FROM stg.sales_batch")).scalar_one()
        new_expected = c.execute(text(
            "SELECT count(*) FROM stg.sales_batch s WHERE NOT EXISTS "
            "(SELECT 1 FROM dw.fact_sales f WHERE f.transaction_id = s.transaction_id)")).scalar_one()
        inserted = c.execute(text("""
            INSERT INTO dw.fact_sales(transaction_id, date_key, time_key, hour_key, store_key, product_key,
                                      quantity, unit_price_idr, revenue_idr, file_id, load_run_id)
            SELECT s.transaction_id,
                   to_char(s.business_date,'YYYYMMDD')::int,
                   (EXTRACT(HOUR FROM s.transaction_time)*100 + EXTRACT(MINUTE FROM s.transaction_time))::int,
                   s.hour_of_day, ds.store_key, dp.product_key,
                   s.quantity, s.unit_price_idr, s.revenue_idr, s.file_id, :run
            FROM stg.sales_batch s
            JOIN dw.dim_store ds   ON ds.store_id_src = s.store_id_src
            JOIN dw.dim_product dp ON dp.product_id_src = s.product_id_src
            ON CONFLICT (transaction_id) DO NOTHING"""), {"run": run_id}).rowcount
        _fault_hook("load_facts_after_insert")  # chaos test: simulasi crash sebelum COMMIT
        if inserted != new_expected:  # rekonsiliasi di dalam transaksi
            raise RuntimeError(f"Rekonsiliasi gagal: diharapkan {new_expected} baris baru, masuk {inserted}. ROLLBACK.")
        dkeys = [r[0] for r in c.execute(text(
            "SELECT DISTINCT to_char(business_date,'YYYYMMDD')::int FROM stg.sales_batch"))]
        if dkeys:
            c.execute(text("DELETE FROM dw.fact_hourly_store_sales WHERE date_key = ANY(:k)"), {"k": dkeys})
            c.execute(text("""
                INSERT INTO dw.fact_hourly_store_sales
                SELECT date_key, hour_key, store_key, count(*), sum(quantity), sum(revenue_idr)
                FROM dw.fact_sales WHERE date_key = ANY(:k) GROUP BY 1,2,3"""), {"k": dkeys})
            c.execute(text("DELETE FROM dw.fact_daily_product_sales WHERE date_key = ANY(:k)"), {"k": dkeys})
            c.execute(text("""
                INSERT INTO dw.fact_daily_product_sales
                SELECT date_key, store_key, product_key, count(*), sum(quantity), sum(revenue_idr),
                       round(sum(revenue_idr)/sum(quantity))
                FROM dw.fact_sales WHERE date_key = ANY(:k) GROUP BY 1,2,3"""), {"k": dkeys})
        # fakta cuaca (sumber eksternal API) - upsert
        nw = c.execute(text("""
            INSERT INTO dw.fact_weather_daily
            SELECT to_char(w.weather_date,'YYYYMMDD')::int, ds.store_key, w.temp_max_c, w.temp_min_c,
                   w.precipitation_mm, w.rain_hours, w.weather_code, (w.precipitation_mm >= 1.0)
            FROM stg.weather_batch w JOIN dw.dim_store ds ON ds.city = w.city
            JOIN dw.dim_date d ON d.full_date = w.weather_date
            ON CONFLICT (date_key, store_key) DO UPDATE SET temp_max_c=EXCLUDED.temp_max_c,
              temp_min_c=EXCLUDED.temp_min_c, precipitation_mm=EXCLUDED.precipitation_mm,
              rain_hours=EXCLUDED.rain_hours, weather_code=EXCLUDED.weather_code,
              is_rainy_day=EXCLUDED.is_rainy_day""")).rowcount
        # harga standar (modus) & varian harga dihitung dari seluruh fakta
        c.execute(text("TRUNCATE dw.product_price_variant"))
        c.execute(text("""
            INSERT INTO dw.product_price_variant
            WITH v AS (SELECT product_key, store_key, unit_price_idr, count(*) n, min(date_key) d0, max(date_key) d1
                       FROM dw.fact_sales GROUP BY 1,2,3),
                 m AS (SELECT DISTINCT ON (product_key) product_key, unit_price_idr std
                       FROM (SELECT product_key, unit_price_idr, count(*) n FROM dw.fact_sales GROUP BY 1,2) x
                       ORDER BY product_key, n DESC)
            SELECT v.product_key, v.store_key, v.unit_price_idr, v.n,
                   to_date(v.d0::text,'YYYYMMDD'), to_date(v.d1::text,'YYYYMMDD'), v.unit_price_idr = m.std
            FROM v JOIN m USING (product_key)"""))
        c.execute(text("""
            UPDATE dw.dim_product p SET standard_price_idr = x.std FROM (
              SELECT DISTINCT ON (product_key) product_key, unit_price_idr std
              FROM (SELECT product_key, unit_price_idr, count(*) n FROM dw.fact_sales GROUP BY 1,2) y
              ORDER BY product_key, n DESC) x WHERE x.product_key = p.product_key"""))
        st = load_state(run_id, "transform")
        if st.get("file_ids"):
            c.execute(text("UPDATE ops.file_manifest SET status='PROCESSED', processed_at=now() "
                           "WHERE file_id = ANY(:ids)"), {"ids": st["file_ids"]})
    save_state(run_id, "load", {"stg_rows": int(stg_rows), "inserted": int(inserted), "date_keys": len(dkeys),
                                "weather_rows": int(nw)})
    record_lineage(run_id, "stg.sales_batch", "dw.fact_sales", "lookup surrogate key + insert idempoten", inserted)
    record_lineage(run_id, "dw.fact_sales", "dw.fact_hourly_store_sales/dw.fact_daily_product_sales",
                   "agregasi incremental per tanggal", len(dkeys))
    return {"rows_in": int(stg_rows), "rows_out": int(inserted),
            "message": f"fact_sales +{inserted}, agregat {len(dkeys)} tanggal, cuaca {nw} baris"}
