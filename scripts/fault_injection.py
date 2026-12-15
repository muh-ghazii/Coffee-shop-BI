"""Uji injeksi kegagalan (chaos test) pada DATABASE UJI terpisah (marcapada_dw_test).

Skenario: API gagal, database terputus, berkas corrupt, data buruk > ambang, data buruk
< ambang, crash di tengah load, berkas dikirim ulang, transaksi duplikat.
DWH produksi TIDAK disentuh. Hasil: reports/evidence/fault_injection.json & .md
Jalankan: python scripts/fault_injection.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.update({"MARCAPADA_HOME": str(ROOT), "DB_NAME": "marcapada_dw_test", "DATA_LAKE_ROOT": "datalake_test",
                   "LANDING_DIR": "data/landing_test", "BACKUP_DIR": "backups_test", "LOG_DIR": "logs"})

import pandas as pd  # noqa: E402

from marcapada import ingest, load_dw, quality, transform  # noqa: E402
from marcapada.db import read_sql, reset_engines  # noqa: E402
from marcapada.init_db import init_database  # noqa: E402
from marcapada.ops import finish_run, start_run  # noqa: E402
from marcapada.pipeline import run_pipeline  # noqa: E402
from marcapada.sources.pos_export import EXPECTED_COLUMNS, export_daily  # noqa: E402

LAND = ROOT / "data/landing_test/pos"
RESULTS = []


def facts() -> tuple[int, int]:
    r = read_sql("SELECT count(*) n, COALESCE(sum(revenue_idr),0) rev FROM dw.fact_sales").iloc[0]
    return int(r.n), int(r.rev)


def last_run() -> dict:
    r = read_sql("SELECT run_id, status, message FROM ops.pipeline_run ORDER BY run_id DESC LIMIT 1").iloc[0]
    tasks = read_sql("SELECT task_name, status, attempt, message FROM ops.task_log WHERE run_id=:r ORDER BY task_log_id",
                     params={"r": int(r.run_id)})
    alerts = read_sql("SELECT severity, message FROM ops.alert_log WHERE run_id=:r", params={"r": int(r.run_id)})
    return {"run_id": int(r.run_id), "status": r.status, "message": r.message,
            "tasks": {t.task_name: t.status for t in tasks.itertuples()},
            "alerts": [f"{a.severity}: {a.message[:160]}" for a in alerts.itertuples()]}


def record(code, name, expected, observed, before, after, extra=None):
    ok = observed.pop("_ok")
    RESULTS.append({"kode": code, "skenario": name, "perilaku_diharapkan": expected, "hasil": "LULUS" if ok else "GAGAL",
                    "fakta_sebelum": before, "fakta_sesudah": after, **observed, **(extra or {})})
    print(f"[{code}] {name}: {'LULUS' if ok else 'GAGAL'}")


def source_rows(d: date, code: str) -> pd.DataFrame:
    src = pd.read_csv(ROOT / "data/source/pos_marcapada_2023H1.csv", dtype=str, keep_default_na=False)
    sid = {"BJM": "1", "BJB": "2", "KTB": "3"}[code]
    return src[(pd.to_datetime(src.transaction_date, format="%Y-%m-%d").dt.date == d) & (src.store_id == sid)].copy()


def main():
    for p in ("datalake_test", "data/landing_test", "backups_test"):
        shutil.rmtree(ROOT / p, ignore_errors=True)
    init_database(reset=True)
    reset_engines()
    export_daily(date(2023, 1, 1), date(2023, 1, 7))
    st = run_pipeline("test-setup", date(2023, 1, 7), with_backup=False)
    base = facts()
    print("baseline", st, base)

    # F1 API cuaca gagal -> retry 3x -> DEGRADED, pipeline lanjut
    b = facts(); rid = start_run("test-F1")
    t0 = time.perf_counter()
    ingest.ingest_weather(rid, date(2023, 1, 1), date(2023, 1, 7), url="https://archive-api.open-meteo.com/v1/endpoint-tidak-ada")
    dur = time.perf_counter() - t0
    finish_run(rid)
    o = last_run(); o["_ok"] = o["status"] == "DEGRADED" and o["tasks"].get("extract_weather") == "DEGRADED"
    o["durasi_retry_dtk"] = round(dur, 1)
    record("F1", "API cuaca gagal (HTTP 404)", "retry 3x dengan backoff 1-2-4 dtk, task DEGRADED, alert WARNING, run tidak gagal",
           o, b, facts())

    # F2 database terputus -> retry koneksi eksponensial lalu gagal terkontrol
    t0 = time.perf_counter()
    env = dict(os.environ, DB_PORT="5499", PYTHONPATH=str(ROOT / "src"))
    cp = subprocess.run([sys.executable, "-c", "from marcapada.db import get_engine; get_engine(retries=3, backoff_s=1)"],
                        env=env, capture_output=True, text=True)
    dur = time.perf_counter() - t0
    warn = [ln for ln in (cp.stdout + cp.stderr).splitlines() if "percobaan" in ln or "ConnectionError" in ln]
    record("F2", "Database tidak dapat dihubungi (port salah/DB mati)",
           "get_engine mencoba 3x (jeda 1-2-4 dtk) lalu ConnectionError; di Airflow task di-retry 2x lalu FAILED + alert",
           {"_ok": cp.returncode != 0 and any("ConnectionError" in w for w in warn), "durasi_dtk": round(dur, 1),
            "log": warn[-4:]}, None, None)

    # F3 berkas corrupt & header salah -> dikarantina, run tetap jalan
    b = facts()
    (LAND / "POS_BJM_20230108.csv").write_bytes(os.urandom(2048))
    (LAND / "POS_BJB_20230108.csv").write_text("id;tanggal;jumlah\n1;2023-01-08;2\n")
    st = run_pipeline("test-F3", date(2023, 1, 8), with_backup=False)
    q = read_sql("SELECT file_name, status, note FROM ops.file_manifest WHERE status='QUARANTINED'")
    o = last_run(); o["_ok"] = len(q) == 2 and facts() == b
    o["berkas_karantina"] = q.to_dict(orient="records")
    record("F3", "Berkas corrupt (biner acak) & header salah", "berkas dipindah ke quarantine/, manifest QUARANTINED, DWH tidak berubah",
           o, b, facts())

    # F4 data buruk > ambang 5% -> quality gate menghentikan load
    b = facts()
    df = source_rows(date(2023, 1, 9), "KTB")
    n_bad = int(len(df) * 0.30)
    idx = df.sample(n_bad, random_state=1).index
    df.loc[idx[: n_bad // 3], "transaction_qty"] = "0"
    df.loc[idx[n_bad // 3: 2 * n_bad // 3], "transaction_date"] = "13/45/23"
    df.loc[idx[2 * n_bad // 3:], "store_id"] = "99"
    df[EXPECTED_COLUMNS].to_csv(LAND / "POS_KTB_20230109.csv", index=False)
    st = run_pipeline("test-F4", date(2023, 1, 9), with_backup=False)
    o = last_run(); o["_ok"] = o["status"] == "FAILED" and o["tasks"].get("quality_gate") == "FAILED" and facts() == b
    o["baris_buruk_disisipkan"] = n_bad
    o["dq_gate"] = read_sql("SELECT details, status FROM ops.dq_result WHERE run_id=:r AND dimension='gate'",
                            params={"r": o["run_id"]}).to_dict(orient="records")
    record("F4", "Batch dengan 30% baris invalid", "quality gate FAIL, load DWH dihentikan, alert CRITICAL, berkas ditahan",
           o, b, facts())
    # tindakan operator: berkas yang ditahan dikarantina setelah diperiksa
    from sqlalchemy import text
    from marcapada.db import get_engine
    with get_engine().begin() as c:
        c.execute(text("UPDATE ops.file_manifest SET status='QUARANTINED', note='ditolak operator setelah gagal quality gate' "
                       "WHERE file_name='POS_KTB_20230109.csv' AND status='INGESTED'"))

    # F5 data buruk < ambang -> baris invalid dikarantina, baris valid dimuat
    b = facts()
    df = source_rows(date(2023, 1, 9), "BJM")
    n_bad = max(1, int(len(df) * 0.02))
    idx = df.sample(n_bad, random_state=2).index
    df.loc[idx, "unit_price"] = "-35000"
    df[EXPECTED_COLUMNS].to_csv(LAND / "POS_BJM_20230109.csv", index=False)
    st = run_pipeline("test-F5", date(2023, 1, 9), with_backup=False)
    o = last_run(); a = facts()
    qn = int(read_sql("SELECT count(*) FROM ops.quarantine_row WHERE run_id=:r", params={"r": o["run_id"]}).iloc[0, 0])
    o["_ok"] = o["status"] in ("SUCCESS", "DEGRADED") and qn == n_bad and a[0] - b[0] == len(df) - n_bad
    o["baris_dikarantina"] = qn; o["baris_dimuat"] = a[0] - b[0]
    record("F5", "Batch dengan 2% harga negatif", "gate LULUS, 2% baris ke ops.quarantine_row (TR-06), sisanya dimuat",
           o, b, a)

    # F6 crash di tengah load -> ROLLBACK, lalu re-run berhasil (idempoten)
    b = facts()
    export_daily(date(2023, 1, 10), date(2023, 1, 10))
    os.environ["MARCAPADA_FAULT"] = "load_facts_after_insert"
    st1 = run_pipeline("test-F6a", date(2023, 1, 10), with_backup=False)
    o1 = last_run(); mid = facts()
    pend = int(read_sql("SELECT count(*) FROM ops.file_manifest WHERE status='INGESTED' AND source_system='pos'").iloc[0, 0])
    os.environ.pop("MARCAPADA_FAULT")
    st2 = run_pipeline("test-F6b", date(2023, 1, 10), with_backup=False)
    o2 = last_run(); a = facts()
    record("F6", "Proses load crash sebelum COMMIT", "transaksi ROLLBACK (DWH utuh), berkas tetap INGESTED, re-run memuat data tanpa duplikasi",
           {"_ok": o1["status"] == "FAILED" and mid == b and pend == 3 and o2["status"] in ("SUCCESS", "DEGRADED") and a[0] > b[0],
            "run_crash": o1["status"], "fakta_setelah_crash": mid, "berkas_tertunda": pend, "run_ulang": o2["status"]}, b, a)

    # F7 berkas dikirim ulang (isi sama) -> DUPLICATE, tidak diproses ulang
    b = facts()
    shutil.copy(ROOT / "data/landing_test/_archive/POS_BJM_20230110.csv", LAND / "POS_BJM_20230110.csv")
    st = run_pipeline("test-F7", date(2023, 1, 10), with_backup=False)
    d = read_sql("SELECT count(*) FROM ops.file_manifest WHERE status='DUPLICATE'").iloc[0, 0]
    o = last_run(); o["_ok"] = int(d) == 1 and facts() == b
    record("F7", "Berkas POS yang sama dikirim ulang", "checksum SHA-256 sudah ada -> manifest DUPLICATE, DWH tidak berubah", o, b, facts())

    # F8 transaksi duplikat dalam berkas -> TR-07
    b = facts()
    df = source_rows(date(2023, 1, 11), "BJB")
    df = pd.concat([df, df.head(5)])
    df[EXPECTED_COLUMNS].to_csv(LAND / "POS_BJB_20230111.csv", index=False)
    st = run_pipeline("test-F8", date(2023, 1, 11), with_backup=False)
    o = last_run(); a = facts()
    qn = read_sql("SELECT rule_code, count(*) n FROM ops.quarantine_row WHERE run_id=:r GROUP BY 1", params={"r": o["run_id"]})
    o["_ok"] = o["status"] in ("SUCCESS", "DEGRADED") and a[0] - b[0] == len(df) - 5
    o["karantina"] = qn.to_dict(orient="records")
    record("F8", "5 transaksi duplikat di dalam berkas", "duplikat dikarantina (TR-07), unique key fact_sales terjaga", o, b, a)

    out = ROOT / "reports/evidence"
    out.mkdir(parents=True, exist_ok=True)
    (out / "fault_injection.json").write_text(json.dumps(RESULTS, indent=2, ensure_ascii=False, default=str))
    md = ["| Kode | Skenario | Perilaku diharapkan | Hasil |", "|---|---|---|---|"]
    md += [f"| {r['kode']} | {r['skenario']} | {r['perilaku_diharapkan']} | {r['hasil']} |" for r in RESULTS]
    (out / "fault_injection.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
