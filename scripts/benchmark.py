"""Uji performa & skalabilitas.

1. Skala data NYATA: 10%, 25%, 50%, 100% hari pertama dataset (tanpa penggandaan).
2. Uji beban SINTETIS berlabel (x2, x4): dataset disalin dengan transaction_id dan tanggal
   digeser (+182 hari per salinan) ke database benchmark terpisah. HANYA untuk mengukur
   perilaku pipeline saat volume bertambah - TIDAK dipakai untuk analisis, ML, atau klaim Volume.
3. Latensi query DWH: fakta atomik vs fakta agregat (periodic snapshot) pada DWH produksi.
4. Format penyimpanan: CSV vs Parquet (ukuran & waktu baca).
Hasil: reports/evidence/benchmark.json & reports/metrics/benchmark_*.csv
"""
from __future__ import annotations

import json
import os
import resource
import shutil
import statistics
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
STAGES = ["extract_pos", "profile_raw", "transform_silver", "quality_gate", "load_staging", "load_dimensions",
          "load_facts", "dq_post_load"]


def worker(label: str, source: str, end: str) -> None:
    os.environ.update({"MARCAPADA_HOME": str(ROOT), "DB_NAME": "marcapada_dw_bench", "DATA_LAKE_ROOT": "datalake_bench",
                       "LANDING_DIR": "data/landing_bench", "SOURCE_CSV": source})
    for p in ("datalake_bench", "data/landing_bench"):
        shutil.rmtree(ROOT / p, ignore_errors=True)
    from marcapada import ingest, load_dw, quality, transform
    from marcapada.db import read_sql
    from marcapada.init_db import init_database
    from marcapada.ops import finish_run, start_run
    from marcapada.sources.pos_export import export_daily
    init_database(reset=True)
    export_daily(date(2023, 1, 1), date.fromisoformat(end))
    rid = start_run(f"bench-{label}")
    t0 = time.perf_counter()
    ingest.ingest_reference(rid); ingest.ingest_pos(rid); ingest.ingest_holidays(rid, years=[2023])
    quality.profile_raw(rid); transform.transform_external(rid); transform.transform_sales(rid)
    quality.quality_gate(rid); load_dw.load_staging(rid); load_dw.load_dimensions(rid); load_dw.load_facts(rid)
    quality.post_load_checks(rid)
    total = time.perf_counter() - t0
    finish_run(rid)
    t = read_sql("SELECT task_name, duration_s FROM ops.task_log WHERE run_id=:r", params={"r": rid})
    rows = int(read_sql("SELECT count(*) FROM dw.fact_sales").iloc[0, 0])
    files = int(read_sql("SELECT count(*) FROM ops.file_manifest WHERE source_system='pos'").iloc[0, 0])
    print("RESULT" + json.dumps({"label": label, "rows": rows, "files": files, "total_s": round(total, 2),
                                 "rows_per_s": round(rows / total, 1),
                                 "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
                                 **{k: float(v) for k, v in zip(t.task_name, t.duration_s) if k in STAGES}}))


def make_synthetic(k: int) -> Path:
    import pandas as pd
    src = pd.read_csv(ROOT / "data/source/pos_marcapada_2023H1.csv", dtype=str, keep_default_na=False)
    d = pd.to_datetime(src.transaction_date, format="%Y-%m-%d")
    parts = []
    for i in range(k):
        p = src.copy()
        p["transaction_id"] = (p.transaction_id.astype(int) + i * 1_000_000).astype(str)
        p["transaction_date"] = (d + timedelta(days=182 * i)).dt.strftime("%Y-%m-%d")
        parts.append(p)
    out = ROOT / f"data/bench/SINTETIS_x{k}_pos_marcapada.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(parts).to_csv(out, index=False)
    return out


def query_latency() -> list[dict]:
    os.environ.update({"MARCAPADA_HOME": str(ROOT)})
    from sqlalchemy import text
    from marcapada.db import get_engine
    pairs = {
        "Pendapatan bulanan per cabang": (
            "SELECT d.month_num, f.store_key, sum(f.revenue_idr) FROM dw.fact_sales f JOIN dw.dim_date d USING(date_key) GROUP BY 1,2",
            "SELECT d.month_num, h.store_key, sum(h.revenue_idr) FROM dw.fact_hourly_store_sales h JOIN dw.dim_date d USING(date_key) GROUP BY 1,2"),
        "Profil transaksi per jam per cabang": (
            "SELECT store_key, hour_key, count(*) FROM dw.fact_sales GROUP BY 1,2",
            "SELECT store_key, hour_key, sum(transactions) FROM dw.fact_hourly_store_sales GROUP BY 1,2"),
        "10 produk teratas per cabang": (
            "SELECT store_key, product_key, sum(revenue_idr) r FROM dw.fact_sales GROUP BY 1,2 ORDER BY r DESC LIMIT 10",
            "SELECT store_key, product_key, sum(revenue_idr) r FROM dw.fact_daily_product_sales GROUP BY 1,2 ORDER BY r DESC LIMIT 10"),
        "Mart harian dashboard (view)": (
            "SELECT count(*) FROM (SELECT d.full_date, s.store_key, sum(f.revenue_idr) FROM dw.fact_sales f JOIN dw.dim_date d USING(date_key) JOIN dw.dim_store s USING(store_key) GROUP BY 1,2) x",
            "SELECT count(*) FROM mart.sales_daily_store"),
    }
    out = []
    with get_engine().connect() as c:
        for name, (atomic, agg) in pairs.items():
            res = {}
            for kind, sql in (("atomik_ms", atomic), ("agregat_ms", agg)):
                c.execute(text(sql)).fetchall()  # pemanasan cache
                ts = []
                for _ in range(7):
                    t0 = time.perf_counter(); c.execute(text(sql)).fetchall(); ts.append((time.perf_counter() - t0) * 1000)
                res[kind] = round(statistics.median(ts), 2)
            out.append({"query": name, **res, "percepatan_x": round(res["atomik_ms"] / res["agregat_ms"], 1)})
        sizes = c.execute(text("SELECT relname, pg_total_relation_size(c.oid) FROM pg_class c JOIN pg_namespace n "
                               "ON n.oid=c.relnamespace WHERE nspname='dw' AND relkind='r' ORDER BY 2 DESC")).fetchall()
    return out, [{"tabel": r[0], "ukuran_mb": round(r[1] / 1e6, 2)} for r in sizes]


def storage() -> dict:
    import io
    import pandas as pd
    csv = ROOT / "data/source/pos_marcapada_2023H1.csv"
    t0 = time.perf_counter(); pd.read_csv(csv); t_csv = time.perf_counter() - t0
    silver = list((ROOT / "datalake/silver/sales").rglob("*.parquet"))
    t0 = time.perf_counter(); pd.concat([pd.read_parquet(p) for p in silver]); t_pq_parts = time.perf_counter() - t0
    df = pd.read_csv(csv)
    buf = io.BytesIO(); df.to_parquet(buf, compression="zstd"); size_single = len(buf.getvalue())
    t0 = time.perf_counter(); pd.read_parquet(io.BytesIO(buf.getvalue())); t_pq = time.perf_counter() - t0
    bronze = sum(p.stat().st_size for p in (ROOT / "datalake/bronze/pos").rglob("*.csv"))
    return {"csv_sumber_mb": round(csv.stat().st_size / 1e6, 2), "baca_csv_dtk": round(t_csv, 3),
            "parquet_zstd_satu_berkas_mb": round(size_single / 1e6, 2), "baca_parquet_dtk": round(t_pq, 3),
            "rasio_kompresi_x": round(csv.stat().st_size / size_single, 1),
            "bronze_csv_543_berkas_mb": round(bronze / 1e6, 2),
            "silver_parquet_543_partisi_mb": round(sum(p.stat().st_size for p in silver) / 1e6, 2),
            "baca_silver_543_partisi_dtk": round(t_pq_parts, 3),
            "catatan": "silver menyimpan kolom turunan tambahan (IDR, revenue, group, size) dan dipartisi per tanggal/cabang"}


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker(*sys.argv[2:5]); return
    src = str(ROOT / "data/source/pos_marcapada_2023H1.csv")
    days = 181
    runs = [(f"nyata_{p}%", src, str(date(2023, 1, 1) + timedelta(days=round(days * p / 100) - 1))) for p in (10, 25, 50, 100)]
    for k in (2, 4):
        syn = make_synthetic(k)
        runs.append((f"SINTETIS_x{k}", str(syn), str(date(2023, 1, 1) + timedelta(days=182 * (k - 1) + 180))))
    results = []
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    for label, s, end in runs:
        cp = subprocess.run([sys.executable, __file__, "--worker", label, s, end], env=env, capture_output=True, text=True)
        line = [ln for ln in cp.stdout.splitlines() if ln.startswith("RESULT")]
        if not line:
            print(cp.stdout[-2000:], cp.stderr[-2000:]); raise SystemExit(1)
        r = json.loads(line[0][6:]); results.append(r); print(r)
    q, sizes = query_latency()
    st = storage()
    import pandas as pd
    (ROOT / "reports/metrics").mkdir(parents=True, exist_ok=True)
    pd.DataFrame(results).to_csv(ROOT / "reports/metrics/benchmark_scale.csv", index=False)
    pd.DataFrame(q).to_csv(ROOT / "reports/metrics/benchmark_query.csv", index=False)
    (ROOT / "reports/evidence/benchmark.json").write_text(json.dumps(
        {"skala": results, "latensi_query": q, "ukuran_tabel_dw": sizes, "penyimpanan": st,
         "lingkungan": {"cpu": os.cpu_count(), "ram_gb": round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)}},
        indent=2, ensure_ascii=False))
    print(json.dumps(q, indent=1, ensure_ascii=False)); print(st)
    shutil.rmtree(ROOT / "data/bench", ignore_errors=True)


if __name__ == "__main__":
    main()
