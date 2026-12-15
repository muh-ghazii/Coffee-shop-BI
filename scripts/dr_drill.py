"""Latihan Disaster Recovery (DR drill).

D1  Skema dw & mart HILANG pada DWH produksi (DROP SCHEMA ... CASCADE)
    -> pg_restore dari dump terbaru -> verifikasi jumlah baris & pendapatan -> RTO.
D2  Kehilangan total DWH & silver -> ekstrak arsip bronze ke lake baru -> daftarkan ulang
    berkas -> transform + quality gate + load ke database baru -> bandingkan dengan produksi.
Hasil: reports/evidence/dr_drill.json
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("MARCAPADA_HOME", str(ROOT))

from sqlalchemy import create_engine, text  # noqa: E402

from marcapada.config import get_settings  # noqa: E402
from marcapada.db import reset_engines  # noqa: E402
from marcapada.lake import reset_lake  # noqa: E402

Q = ("SELECT (SELECT count(*) FROM dw.fact_sales), (SELECT COALESCE(sum(revenue_idr),0) FROM dw.fact_sales), "
     "(SELECT count(*) FROM dw.fact_hourly_store_sales), (SELECT count(*) FROM dw.fact_daily_product_sales), "
     "(SELECT count(*) FROM dw.dim_product)")


def snapshot(db: str) -> list:
    s = get_settings()
    e = create_engine(s.dsn("admin").rsplit("/", 1)[0] + f"/{db}")
    with e.connect() as c:
        r = [int(x) for x in c.execute(text(Q)).one()]
    e.dispose()
    return r


def privileges() -> dict:
    s = get_settings()
    e = create_engine(s.dsn("admin"))
    with e.connect() as c:
        r = c.execute(text("SELECT has_schema_privilege(:e,'dw','USAGE'), has_schema_privilege(:b,'mart','USAGE'), "
                           "has_schema_privilege(:m,'dw','USAGE')"),
                      {"e": s.etl_user, "b": s.bi_user, "m": s.ml_user}).one()
    e.dispose()
    return {"etl_user_usage_dw": r[0], "bi_reader_usage_mart": r[1], "ml_user_usage_dw": r[2]}


def main():
    s = get_settings()
    env = dict(os.environ)
    if s.db_admin_password:
        env["PGPASSWORD"] = s.db_admin_password
    out = {}
    base = snapshot(s.db_name)
    dumps = sorted((s.backup_dir / "db").glob("marcapada_dw_*.dump"))
    tars = sorted((s.backup_dir / "bronze").glob("bronze_*.tar.gz"))
    dump, tgz = dumps[-1], tars[-1]

    # ---------------- D1
    admin = create_engine(s.dsn("admin"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("DROP SCHEMA dw CASCADE"))  # bencana: skema DWH terhapus (mart ikut hilang)
        c.execute(text("DROP SCHEMA IF EXISTS mart CASCADE"))
    admin.dispose()
    t0 = time.perf_counter()
    admin = create_engine(s.dsn("admin"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:  # pg_restore -n tidak membuat objek SCHEMA-nya sendiri
        c.execute(text("CREATE SCHEMA IF NOT EXISTS dw; CREATE SCHEMA IF NOT EXISTS mart"))
    admin.dispose()
    subprocess.run(["pg_restore", "-h", s.db_host, "-p", str(s.db_port), "-U", s.db_admin_user, "-d", s.db_name,
                    "-n", "dw", "-n", "mart", "--exit-on-error", str(dump)],
                   check=True, env=env, capture_output=True, text=True)
    priv_before = privileges()
    from marcapada.init_db import apply_grants
    apply_grants()  # langkah wajib runbook DR: ACL skema tidak ikut ter-restore oleh pg_restore -n
    rto1 = time.perf_counter() - t0
    priv_after = privileges()
    after = snapshot(s.db_name)
    out["D1"] = {"skenario": "skema dw & mart terhapus pada DWH produksi", "backup": dump.name,
                 "sebelum": base, "sesudah_restore": after, "cocok": base == after, "rto_detik": round(rto1, 2),
                 "hak_akses_setelah_pg_restore": priv_before, "hak_akses_setelah_apply_grants": priv_after,
                 "temuan": "pg_restore -n memulihkan tabel & GRANT tabel, tetapi tidak GRANT USAGE pada skema; "
                           "runbook DR menambahkan langkah apply_grants()"}
    print("D1", out["D1"])

    # ---------------- D2
    db2, lake2 = f"{s.db_name}_rebuild", ROOT / "datalake_rebuild"
    shutil.rmtree(lake2, ignore_errors=True)
    t0 = time.perf_counter()
    lake2.mkdir()
    with tarfile.open(tgz) as tar:
        tar.extractall(lake2, filter="data")
    os.environ.update({"DB_NAME": db2, "DATA_LAKE_ROOT": str(lake2), "LANDING_DIR": "data/landing_rebuild"})
    reset_engines(); reset_lake()
    from marcapada import ingest, load_dw, quality, transform
    from marcapada.init_db import init_database
    from marcapada.ops import finish_run, start_run
    init_database(reset=True)
    rid = start_run("dr-rebuild")
    ingest.register_bronze_pos(rid)
    transform.transform_external(rid)
    quality.profile_raw(rid)
    transform.transform_sales(rid)
    quality.quality_gate(rid)
    load_dw.load_staging(rid)
    load_dw.load_dimensions(rid)
    load_dw.load_facts(rid)
    quality.post_load_checks(rid)
    st = finish_run(rid)
    rto2 = time.perf_counter() - t0
    rebuilt = snapshot(db2)
    out["D2"] = {"skenario": "DWH & silver hilang total; dibangun ulang dari arsip bronze", "arsip": tgz.name,
                 "produksi": base, "hasil_rebuild": rebuilt, "cocok": rebuilt[:2] == base[:2], "status_run": st,
                 "rto_detik": round(rto2, 2),
                 "catatan": "fact_weather tidak termasuk perbandingan; cuaca dimuat ulang dari bronze/weather"}
    print("D2", out["D2"])
    out["RPO"] = "<= 24 jam (backup harian setelah run sukses); bronze immutable + arsip landing -> data POS dapat diproses ulang"
    (ROOT / "reports/evidence/dr_drill.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
