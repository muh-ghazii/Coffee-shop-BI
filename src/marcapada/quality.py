"""Data profiling, Data Quality checks, dan Quality Gate.

Pre-load  (sebelum DWH): completeness, validity, range, uniqueness, referential,
           consistency, accuracy (rekonsiliasi), timeliness -> QUALITY GATE
Post-load (sesudah DWH): referential integrity FK, rekonsiliasi fakta vs agregat,
           rekonsiliasi silver vs DWH.
"""
from __future__ import annotations

import json
import logging

import numpy as np
import pandas as pd
from sqlalchemy import text

from .config import get_settings
from .db import get_engine, read_sql
from .lake import get_lake
from .ops import QualityGateFailed, alert, to_json, tracked_task
from .transform import load_state, pending_pos_files, read_bronze_batch, save_state

log = logging.getLogger("marcapada.quality")


def _write(run_id: int, stage: str, rows: list[dict]) -> None:
    with get_engine().begin() as c:
        c.execute(text(
            "INSERT INTO ops.dq_result(run_id,stage,check_name,dimension,table_name,total_rows,failed_rows,"
            "pass_rate,threshold,status,details) VALUES (:run_id,:stage,:check_name,:dimension,:table_name,"
            ":total_rows,:failed_rows,:pass_rate,:threshold,:status,:details)"),
            [{**r, "run_id": run_id, "stage": stage} for r in rows])


def _check(name: str, dim: str, table: str, total: int, failed: int, threshold: float = 1.0,
           warn_only: bool = False, details: str = "") -> dict:
    pr = 1.0 if total == 0 else 1 - failed / total
    status = "PASS" if pr >= threshold else ("WARN" if warn_only else "FAIL")
    return {"check_name": name, "dimension": dim, "table_name": table, "total_rows": int(total),
            "failed_rows": int(failed), "pass_rate": round(pr, 4), "threshold": threshold,
            "status": status, "details": details}


@tracked_task("profile_raw")
def profile_raw(run_id: int) -> dict:
    """Profil data mentah batch: jumlah baris, null, distinct, min/max, celah ID, variasi harga."""
    files = pending_pos_files()
    if files.empty:
        return {"rows_in": 0, "skipped": True, "message": "tidak ada berkas baru untuk diprofil"}
    raw = read_bronze_batch(files)
    cols = [c for c in raw.columns if not c.startswith("_") and c not in ("file_id", "file_business_date")]
    tx = pd.to_numeric(raw["transaction_id"], errors="coerce")
    price = pd.to_numeric(raw["unit_price"], errors="coerce")
    qty = pd.to_numeric(raw["transaction_qty"], errors="coerce")
    prof = {
        "rows": int(len(raw)), "columns": len(cols), "files": int(len(files)),
        "bytes": int(get_lake().size("bronze/pos")),
        "null_or_empty": {c: int((raw[c] == "").sum()) for c in cols},
        "distinct": {c: int(raw[c].nunique()) for c in cols},
        "transaction_id": {"min": int(tx.min()), "max": int(tx.max()),
                           "gaps": int(tx.max() - tx.min() + 1 - tx.nunique())},
        "qty": {"min": float(qty.min()), "max": float(qty.max()), "mean": round(float(qty.mean()), 4)},
        "unit_price": {"min": float(price.min()), "max": float(price.max()), "mean": round(float(price.mean()), 4)},
        "products_multi_price": int(raw.groupby("product_id")["unit_price"].nunique().gt(1).sum()),
        "date_range": [str(files["business_date"].min()), str(files["business_date"].max())],
        "rows_per_store": raw.groupby("store_id").size().astype(int).to_dict(),
        "dup_full_rows": int(raw[cols].duplicated().sum()),
    }
    # IQR outlier qty & price (informasi awal; tidak dikarantina karena valid secara bisnis)
    for name, s in (("qty", qty), ("unit_price", price)):
        q1, q3 = s.quantile([.25, .75])
        prof[f"outlier_iqr_{name}"] = int(((s < q1 - 1.5 * (q3 - q1)) | (s > q3 + 1.5 * (q3 - q1))).sum())
    save_state(run_id, "profile", prof)
    s = get_settings()
    (s.reports_dir / "metrics").mkdir(parents=True, exist_ok=True)
    (s.reports_dir / "metrics" / f"profile_run_{run_id}.json").write_text(to_json(prof))
    return {"rows_in": prof["rows"], "rows_out": prof["rows"],
            "message": f"{prof['files']} berkas, gaps ID={prof['transaction_id']['gaps']}, "
                       f"produk multi-harga={prof['products_multi_price']}"}


@tracked_task("quality_gate")
def quality_gate(run_id: int) -> dict:
    st = load_state(run_id, "transform")
    stats = st.get("stats", {})
    total = stats.get("rows_raw", 0)
    if total == 0:
        return {"skipped": True, "message": "tidak ada data baru"}
    s = get_settings()
    thr = s.quality_gate_max_invalid_pct
    by = stats.get("by_rule", {})
    rows = [
        _check("kolom wajib terisi (TR-05)", "completeness", "bronze.pos", total, by.get("TR-05", 0)),
        _check("tipe data valid (TR-03)", "validity", "bronze.pos", total, by.get("TR-03", 0)),
        _check("format tanggal & konsistensi berkas (TR-01)", "validity", "bronze.pos", total, by.get("TR-01", 0)),
        _check("format jam (TR-02)", "validity", "bronze.pos", total, by.get("TR-02", 0)),
        _check("rentang qty/harga/jam operasional (TR-06)", "validity", "bronze.pos", total, by.get("TR-06", 0)),
        _check("transaction_id unik (TR-07)", "uniqueness", "bronze.pos", total, by.get("TR-07", 0)),
        _check("cabang & atribut produk konsisten (TR-08)", "integrity", "bronze.pos", total, by.get("TR-08", 0)),
    ]
    # akurasi: rekonsiliasi nilai POS (bronze) vs silver (harus sama, toleransi pembulatan Rp100)
    exp = stats["revenue_src_total"]
    got = stats["revenue_idr_total"]
    diff_pct = abs(got - exp) / exp * 100 if exp else 0
    rows.append(_check("rekonsiliasi pendapatan bronze vs silver", "accuracy", "silver.sales", 1,
                       int(diff_pct > 0.5), details=f"selisih {diff_pct:.4f}% (toleransi 0,5% pembulatan)"))
    # konsistensi: perubahan harga produk (informasi, WARN bila banyak)
    rows.append(_check("perubahan harga terhadap harga modus (TR-12)", "consistency", "silver.sales",
                       stats["rows_clean"], stats.get("price_changed_rows", 0), threshold=0.95, warn_only=True,
                       details="flag disimpan, baris tidak dikarantina"))
    prof = load_state(run_id, "profile")
    if prof:
        gaps = prof["transaction_id"]["gaps"]
        span = prof["transaction_id"]["max"] - prof["transaction_id"]["min"] + 1
        rows.append(_check("kelengkapan nomor transaksi (celah ID)", "completeness", "bronze.pos", span, gaps,
                           threshold=0.99, warn_only=True, details=f"{gaps} nomor tidak muncul; dikonfirmasi ke pemilik data"))
    invalid_pct = stats["rows_quarantined"] / total * 100
    gate = _check(f"QUALITY GATE: baris invalid <= {thr}%", "gate", "batch", total, stats["rows_quarantined"],
                  threshold=1 - thr / 100, details=f"invalid {invalid_pct:.3f}%")
    rows.append(gate)
    _write(run_id, "pre_load", rows)
    if gate["status"] == "FAIL":
        with get_engine().begin() as c:
            c.execute(text("UPDATE ops.file_manifest SET note='ditahan quality gate run '||:r "
                           "WHERE file_id = ANY(:ids)"), {"r": str(run_id), "ids": st["file_ids"]})
        raise QualityGateFailed(f"{invalid_pct:.2f}% baris invalid melebihi ambang {thr}% -> load DWH dihentikan")
    warn = sum(r["status"] == "WARN" for r in rows)
    return {"rows_in": total, "rows_out": stats["rows_clean"],
            "message": f"LULUS: invalid {invalid_pct:.3f}% ({len(rows)} cek, {warn} WARN)"}


@tracked_task("dq_post_load")
def post_load_checks(run_id: int) -> dict:
    q = lambda sql: int(read_sql(sql).iloc[0, 0])
    rows = []
    for dim, col in (("dim_date", "date_key"), ("dim_time", "time_key"), ("dim_hour", "hour_key"),
                     ("dim_store", "store_key"), ("dim_product", "product_key")):
        orphan = q(f"SELECT count(*) FROM dw.fact_sales f LEFT JOIN dw.{dim} d USING ({col}) WHERE d.{col} IS NULL")
        rows.append(_check(f"FK fact_sales -> {dim}", "integrity", "dw.fact_sales", q("SELECT count(*) FROM dw.fact_sales"), orphan))
    tot_fact = q("SELECT COALESCE(SUM(revenue_idr),0) FROM dw.fact_sales")
    tot_hour = q("SELECT COALESCE(SUM(revenue_idr),0) FROM dw.fact_hourly_store_sales")
    tot_prod = q("SELECT COALESCE(SUM(revenue_idr),0) FROM dw.fact_daily_product_sales")
    rows.append(_check("rekonsiliasi fact_sales vs fact_hourly_store_sales", "consistency", "dw", 1, int(tot_fact != tot_hour),
                       details=f"{tot_fact} vs {tot_hour}"))
    rows.append(_check("rekonsiliasi fact_sales vs fact_daily_product_sales", "consistency", "dw", 1, int(tot_fact != tot_prod),
                       details=f"{tot_fact} vs {tot_prod}"))
    calc_bad = q("SELECT count(*) FROM dw.fact_sales WHERE revenue_idr <> quantity*unit_price_idr")
    rows.append(_check("revenue = qty x harga", "accuracy", "dw.fact_sales", q("SELECT count(*) FROM dw.fact_sales"), calc_bad))
    dup = q("SELECT count(*) - count(DISTINCT transaction_id) FROM dw.fact_sales")
    rows.append(_check("transaction_id unik di DWH", "uniqueness", "dw.fact_sales", q("SELECT count(*) FROM dw.fact_sales"), dup))
    st = load_state(run_id, "load")
    if st:
        rows.append(_check("rekonsiliasi staging vs baris baru DWH", "accuracy", "dw.fact_sales", 1,
                           int(st.get("stg_rows", 0) != st.get("inserted", 0)),
                           details=f"stg={st.get('stg_rows')} inserted={st.get('inserted')}"))
    missing_days = q("SELECT count(*) FROM (SELECT d.full_date FROM dw.dim_date d WHERE d.full_date BETWEEN "
                     "(SELECT min(full_date) FROM dw.dim_date d2 JOIN dw.fact_hourly_store_sales h USING(date_key)) AND "
                     "(SELECT max(full_date) FROM dw.dim_date d3 JOIN dw.fact_hourly_store_sales h USING(date_key)) "
                     "EXCEPT SELECT d.full_date FROM dw.dim_date d JOIN dw.fact_hourly_store_sales h USING(date_key)) x")
    rows.append(_check("tidak ada hari kosong dalam rentang data", "completeness", "dw.fact_hourly_store_sales",
                       1, int(missing_days > 0), warn_only=True, details=f"{missing_days} hari tanpa transaksi"))
    _write(run_id, "post_load", rows)
    fails = [r["check_name"] for r in rows if r["status"] == "FAIL"]
    if fails:
        alert("CRITICAL", f"Post-load DQ gagal: {fails}", run_id, "dq_post_load")
        raise RuntimeError(f"post-load DQ gagal: {fails}")
    return {"rows_out": len(rows), "message": f"{len(rows)} cek post-load LULUS"}
