"""Transform: bronze -> silver (clean / validated / standardized / enriched).

Kode aturan (dirujuk di laporan dan di ops.quarantine_row.rule_code):
  TR-01 parsing tanggal YYYY-MM-DD + konsistensi dengan tanggal pada nama berkas
  TR-02 parsing jam H:mm:ss
  TR-03 konversi tipe data (int/float)
  TR-04 standardisasi teks (trim, spasi ganda, kapitalisasi kategori kanonik)
  TR-05 missing value pada kolom wajib -> karantina (tidak diimputasi: transaksi
        tanpa produk/harga tidak dapat ditebak secara sah)
  TR-06 validasi rentang (qty 1..50, harga Rp1.000..Rp1.000.000, jam operasional)
  TR-07 duplikat (dalam batch dan terhadap DWH) -> karantina
  TR-08 integritas referensial (cabang ada di master) & konsistensi atribut produk
  TR-09 standardisasi harga Rupiah, pembulatan Rp100 (lihat standardize.py)
  TR-10 pemetaan store_id POS ke kode cabang master (lihat standardize.py)
  TR-11 derivasi kolom: revenue_idr, hour_of_day, product_size, product_group
  TR-12 business rule: flag perubahan harga terhadap harga modus produk
"""
from __future__ import annotations

import io
import json
import logging

import numpy as np
import pandas as pd
from sqlalchemy import text

from .config import get_settings
from .db import get_engine, read_sql
from .lake import get_lake, read_parquet, write_parquet
from .standardize import PRODUCT_GROUP, product_size, to_idr
from .ops import record_lineage, to_json, tracked_task
from .sources.external import parse_weather

log = logging.getLogger("marcapada.transform")
REQUIRED = ["transaction_id", "transaction_date", "transaction_time", "transaction_qty", "store_id",
            "product_id", "unit_price", "product_category", "product_type", "product_detail"]
CANON_CATEGORY = {k.lower(): k for k in PRODUCT_GROUP}


def state_key(run_id: int, name: str) -> str:
    return f"_state/run_{run_id}/{name}.json"


def save_state(run_id: int, name: str, obj: dict) -> None:
    get_lake().put_bytes(state_key(run_id, name), to_json(obj).encode())


def load_state(run_id: int, name: str) -> dict:
    lake = get_lake()
    k = state_key(run_id, name)
    return json.loads(lake.get_bytes(k)) if lake.exists(k) else {}


def pending_pos_files() -> pd.DataFrame:
    return read_sql("SELECT file_id, file_name, bronze_key, business_date, store_id_src, row_count "
                    "FROM ops.file_manifest WHERE source_system='pos' AND status='INGESTED' "
                    "ORDER BY business_date, store_id_src")


def read_bronze_batch(files: pd.DataFrame) -> pd.DataFrame:
    lake = get_lake()
    frames = []
    for f in files.itertuples():
        df = pd.read_csv(io.BytesIO(lake.get_bytes(f.bronze_key)), dtype=str, keep_default_na=False)
        df["file_id"] = f.file_id
        df["file_business_date"] = pd.Timestamp(f.business_date).date()
        df["_row_in_file"] = np.arange(len(df)) + 2  # nomor baris di berkas (header = 1)
        frames.append(df)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def apply_rules(raw: pd.DataFrame, known_tx: set[int], store_ids: set[int],
                known_products: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Kembalikan (clean, quarantine, statistik per aturan). Fungsi murni -> mudah diuji."""
    df = raw.copy()
    reason = pd.Series("", index=df.index, dtype=object)
    code = pd.Series("", index=df.index, dtype=object)

    def flag(mask: pd.Series, rule: str, why: str) -> None:
        m = mask & (code == "")
        code[m] = rule
        reason[m] = why

    # TR-04 standardisasi teks
    for c in df.columns:
        if df[c].dtype == object and c not in ("file_business_date",):
            df[c] = df[c].astype(str).str.strip().str.replace(r"\s+", " ", regex=True)
    df["product_category"] = df["product_category"].map(lambda x: CANON_CATEGORY.get(x.lower(), x))

    # TR-05 missing value
    missing = df[REQUIRED].isin(["", "nan", "NaN", "None", "NULL"]).any(axis=1)
    flag(missing, "TR-05", "nilai kolom wajib kosong")

    # TR-03 tipe data
    tx = pd.to_numeric(df["transaction_id"], errors="coerce")
    qty = pd.to_numeric(df["transaction_qty"], errors="coerce")
    sid = pd.to_numeric(df["store_id"], errors="coerce")
    pid = pd.to_numeric(df["product_id"], errors="coerce")
    price = pd.to_numeric(df["unit_price"], errors="coerce")
    bad_type = tx.isna() | qty.isna() | sid.isna() | pid.isna() | price.isna() | (qty % 1 != 0)
    flag(bad_type, "TR-03", "tipe data tidak valid (angka tidak dapat dikonversi)")

    # TR-01 tanggal & TR-02 jam
    dt = pd.to_datetime(df["transaction_date"], format="%Y-%m-%d", errors="coerce")
    flag(dt.isna(), "TR-01", "format tanggal tidak valid (harus YYYY-MM-DD)")
    flag(dt.dt.date != df["file_business_date"], "TR-01", "tanggal transaksi berbeda dengan tanggal berkas ekspor")
    tm = pd.to_datetime(df["transaction_time"], format="%H:%M:%S", errors="coerce")
    flag(tm.isna(), "TR-02", "format jam tidak valid (harus H:mm:ss)")

    # TR-06 rentang nilai
    flag((qty < 1) | (qty > 50), "TR-06", "kuantitas di luar rentang 1..50")
    flag((price < 1_000) | (price > 1_000_000), "TR-06", "harga satuan di luar rentang wajar Rp1.000..Rp1.000.000")
    hour = tm.dt.hour
    flag((hour < 6) | (hour > 21), "TR-06", "jam transaksi di luar jam operasional 06.00-21.59 WITA")

    # TR-08 referensial cabang
    flag(~sid.isin(list(store_ids)), "TR-08", "store_id tidak terdaftar di master cabang")

    # TR-08 konsistensi atribut produk terhadap DWH
    if not known_products.empty:
        kp = known_products.set_index("product_id_src")
        m = df.assign(_pid=pid).join(kp, on="_pid", rsuffix="_dw")
        conflict = m["product_name"].notna() & (
            (m["product_detail"] != m["product_name"]) | (m["product_category"] != m["product_category_dw"]))
        flag(conflict, "TR-08", "atribut produk bertentangan dengan dim_product")

    # TR-07 duplikat
    dup_batch = tx.duplicated(keep="first") & tx.notna()
    flag(dup_batch, "TR-07", "transaction_id duplikat di dalam batch")
    flag(tx.isin(list(known_tx)), "TR-07", "transaction_id sudah ada di data warehouse")

    bad = code != ""
    quarantine = raw.loc[bad].copy()
    quarantine["rule_code"] = code[bad]
    quarantine["reason"] = reason[bad]

    ok = ~bad
    clean = pd.DataFrame({
        "transaction_id": tx[ok].astype("int64"),
        "business_date": dt[ok].dt.date,
        "transaction_time": tm[ok].dt.strftime("%H:%M:%S"),
        "hour_of_day": hour[ok].astype("int16"),
        "store_id_src": sid[ok].astype("int32"),
        "product_id_src": pid[ok].astype("int32"),
        "product_category": df.loc[ok, "product_category"],
        "product_type": df.loc[ok, "product_type"],
        "product_detail": df.loc[ok, "product_detail"],
        "quantity": qty[ok].astype("int32"),
        "unit_price_src": price[ok].round(0),
        "file_id": df.loc[ok, "file_id"].astype("int64"),
    })
    # TR-09 standardisasi harga / TR-11 derivasi
    clean["unit_price_idr"] = to_idr(clean["unit_price_src"])
    clean["revenue_idr"] = clean["quantity"].astype("int64") * clean["unit_price_idr"]
    clean["product_size"] = product_size(clean["product_detail"])
    clean["product_group"] = clean["product_category"].map(PRODUCT_GROUP).fillna("Lainnya")
    # TR-12 flag perubahan harga (berbeda dengan harga modus produk dalam batch)
    modal = clean.groupby("product_id_src")["unit_price_idr"].agg(lambda s: s.mode().iloc[0])
    clean["price_changed_flag"] = clean["unit_price_idr"] != clean["product_id_src"].map(modal)

    stats = {
        "rows_raw": int(len(raw)), "rows_clean": int(ok.sum()), "rows_quarantined": int(bad.sum()),
        "by_rule": {k: int(v) for k, v in code[bad].value_counts().items()},
        "missing_cells": int(raw[REQUIRED].isin(["", "nan", "NaN", "None", "NULL"]).sum().sum()),
        "price_changed_rows": int(clean["price_changed_flag"].sum()),
        "revenue_src_total": float((qty[ok] * price[ok]).sum()),
        "revenue_idr_total": int(clean["revenue_idr"].sum()),
    }
    return clean, quarantine, stats


@tracked_task("transform_silver")
def transform_sales(run_id: int) -> dict:
    files = pending_pos_files()
    if files.empty:
        save_state(run_id, "transform", {"silver_keys": [], "file_ids": [], "stats": {"rows_raw": 0}})
        return {"rows_in": 0, "rows_out": 0, "skipped": True, "message": "tidak ada berkas POS baru"}
    raw = read_bronze_batch(files)
    known_tx = set(read_sql("SELECT transaction_id FROM dw.fact_sales WHERE transaction_id = ANY(:ids)",
                            params={"ids": pd.to_numeric(raw["transaction_id"], errors="coerce")
                                    .dropna().astype(int).tolist()})["transaction_id"])
    s = get_settings()
    stores = pd.read_excel(s.reference_dir / "store_master.xlsx")
    known_products = read_sql("SELECT product_id_src, product_name, product_category FROM dw.dim_product")
    clean, quarantine, stats = apply_rules(raw, known_tx, set(stores["store_id_src"].astype(int)), known_products)

    # simpan silver per partisi (business_date, store) -> deterministik & idempoten
    keys = []
    for (d, sid), part in clean.groupby(["business_date", "store_id_src"]):
        k = f"silver/sales/business_date={d}/store_id={sid}/part.parquet"
        write_parquet(k, part.reset_index(drop=True))
        keys.append(k)
    # karantina baris
    if not quarantine.empty:
        recs = [(run_id, int(r.file_id), r.rule_code, r.reason,
                 to_json({c: r[c] for c in quarantine.columns if c not in ("rule_code", "reason")}))
                for _, r in quarantine.iterrows()]
        with get_engine().begin() as c:
            c.execute(text("INSERT INTO ops.quarantine_row(run_id,file_id,rule_code,reason,source_row) "
                           "VALUES (:r,:f,:rc,:re,CAST(:s AS JSONB))"),
                      [{"r": a, "f": b, "rc": cc, "re": d, "s": e} for a, b, cc, d, e in recs])
        write_parquet(f"quarantine/run_{run_id}/rows.parquet", quarantine.astype(str))
    save_state(run_id, "transform", {"silver_keys": keys, "file_ids": files["file_id"].astype(int).tolist(),
                                     "stats": stats,
                                     "date_min": str(clean["business_date"].min()) if len(clean) else None,
                                     "date_max": str(clean["business_date"].max()) if len(clean) else None})
    record_lineage(run_id, "bronze/pos", "silver/sales", "TR-01..TR-12 clean/validate/standardize", len(clean))
    return {"rows_in": stats["rows_raw"], "rows_out": stats["rows_clean"],
            "message": f"{len(files)} berkas, karantina {stats['rows_quarantined']} baris {stats['by_rule']}"}


@tracked_task("transform_external")
def transform_external(run_id: int) -> dict:
    """bronze holiday + weather (JSON) -> silver parquet."""
    lake = get_lake()
    out = {}
    hol_keys = lake.list("bronze/holiday")
    if hol_keys:
        body = json.loads(lake.get_bytes(hol_keys[-1]))
        nat = pd.DataFrame(body["national_holidays"])
        nat = nat.groupby("date", as_index=False)["name"].agg(" / ".join)
        cuti = pd.DataFrame(body["cuti_bersama"])[["date", "name"]]
        ram = pd.DataFrame(body["ramadan"])
        write_parquet("silver/calendar/national_holidays.parquet", nat)
        write_parquet("silver/calendar/cuti_bersama.parquet", cuti)
        write_parquet("silver/calendar/ramadan.parquet", ram)
        out["holidays"] = len(nat)
    w_keys = lake.list("bronze/weather")
    if w_keys:
        frames = []
        for k in w_keys:
            try:
                frames.append(parse_weather(lake.get_bytes(k)).assign(_key=k))
            except Exception as exc:  # JSON corrupt -> lewati berkas, catat
                log.warning("Berkas cuaca %s rusak, dilewati: %s", k, exc)
        if frames:
            w = pd.concat(frames).sort_values("_key").drop_duplicates(["city", "weather_date"], keep="last")
            w = w.drop(columns="_key")
            write_parquet("silver/weather/weather_daily.parquet", w)
            out["weather_rows"] = len(w)
    record_lineage(run_id, "bronze/holiday+bronze/weather", "silver/calendar+silver/weather",
                   "parse JSON, dedup city-date", sum(out.values()) if out else 0)
    return {"rows_out": sum(out.values()) if out else 0, "message": to_json(out)}


def silver_sales(keys: list[str] | None = None) -> pd.DataFrame:
    keys = keys if keys is not None else get_lake().list("silver/sales")
    return read_parquet(keys)
