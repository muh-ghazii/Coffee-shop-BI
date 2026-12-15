"""Backup & Disaster Recovery.

* backup database : pg_dump -Fc (skema ops, stg, dw, ml, mart) -> backups/db/
* backup raw data : arsip tar.gz bronze/ (sumber kebenaran untuk reprocessing) -> backups/bronze/
* verifikasi      : checksum SHA-256 + restore penuh ke database sementara + rekonsiliasi
* retensi         : simpan 1 cadangan terakhir per hari selama BACKUP_KEEP_DAILY hari
                    + 1 per minggu ISO selama BACKUP_KEEP_WEEKLY minggu (GFS sederhana)
Silver/gold TIDAK dicadangkan: dapat dibangun ulang dari bronze (reprocess).
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import subprocess
import tarfile
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, text

from .config import get_settings
from .db import get_engine
from .lake import get_lake
from .ops import tracked_task

log = logging.getLogger("marcapada.backup")


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _pg_env() -> dict:
    s = get_settings()
    env = dict(os.environ)
    if s.db_admin_password:
        env["PGPASSWORD"] = s.db_admin_password
    return env


def _run_pg(cmd: list[str]) -> None:
    """Jalankan pg_dump/pg_restore; bila gagal, tampilkan pesan stderr aslinya di log.

    Tanpa ini, capture_output=True menelan pesan error sehingga log hanya berisi
    'returned non-zero exit status 1' tanpa penyebab.
    """
    res = subprocess.run(cmd, env=_pg_env(), capture_output=True, text=True)
    if res.returncode != 0:
        tail = "\n".join(res.stderr.strip().splitlines()[-15:])
        raise RuntimeError(f"{cmd[0]} gagal (exit {res.returncode}):\n{tail}")


def _log(run_id, btype, path: Path, status: str, note: str = "") -> int:
    with get_engine().begin() as c:
        return c.execute(text("INSERT INTO ops.backup_log(run_id,backup_type,file_path,sha256,size_bytes,status,note)"
                              " VALUES (:r,:t,:p,:h,:sz,:s,:n) RETURNING backup_id"),
                         {"r": run_id, "t": btype, "p": str(path), "h": _sha(path) if path.exists() else None,
                          "sz": path.stat().st_size if path.exists() else None, "s": status, "n": note}).scalar_one()


def _archive_bronze(tgz: Path) -> int:
    """Arsipkan seluruh objek bronze/ ke tar.gz melalui abstraksi Data Lake.

    Membaca lewat get_lake() (bukan path lokal) agar berjalan untuk kedua backend:
    folder datalake/ (local) maupun bucket MinIO (s3, dipakai di Docker Compose).
    """
    lake = get_lake()
    keys = lake.list("bronze/")
    if not keys:
        raise FileNotFoundError("Data Lake bronze/ kosong: tidak ada data mentah untuk dicadangkan")
    with tarfile.open(tgz, "w:gz") as tar:
        for key in keys:
            data = lake.get_bytes(key)
            info = tarfile.TarInfo(name=key)          # key sudah diawali 'bronze/'
            info.size = len(data)
            info.mtime = int(time.time())
            tar.addfile(info, io.BytesIO(data))
    return len(keys)


@tracked_task("backup")
def run_backup(run_id: int) -> dict:
    s = get_settings()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dbdir = s.backup_dir / "db"
    brdir = s.backup_dir / "bronze"
    dbdir.mkdir(parents=True, exist_ok=True)
    brdir.mkdir(parents=True, exist_ok=True)
    dump = dbdir / f"marcapada_dw_{ts}.dump"
    cmd = ["pg_dump", "-h", s.db_host, "-p", str(s.db_port), "-U", s.db_admin_user, "-d", s.db_name,
           "-Fc", "-Z", "6", "-n", "ops", "-n", "stg", "-n", "dw", "-n", "ml", "-n", "mart", "-f", str(dump)]
    _run_pg(cmd)
    _log(run_id, "database", dump, "CREATED")
    tgz = brdir / f"bronze_{ts}.tar.gz"
    n_obj = _archive_bronze(tgz)
    _log(run_id, "bronze", tgz, "CREATED", note=f"{n_obj} objek bronze")
    purged = apply_retention()
    return {"rows_out": 2, "message": f"{dump.name} ({dump.stat().st_size/1e6:.2f} MB), "
                                      f"{tgz.name} ({tgz.stat().st_size/1e6:.2f} MB), purge={purged}"}


def apply_retention() -> int:
    """GFS sederhana: harian KEEP_DAILY hari terakhir + mingguan KEEP_WEEKLY minggu terakhir."""
    s = get_settings()
    purged = 0
    for sub, pattern in (("db", "marcapada_dw_*.dump"), ("bronze", "bronze_*.tar.gz")):
        files = sorted((s.backup_dir / sub).glob(pattern))
        def stamp(p: Path) -> datetime:
            return datetime.strptime("_".join(p.stem.replace(".tar", "").split("_")[-2:]), "%Y%m%d_%H%M%S")
        keep: set[Path] = set()
        by_day: dict = {}
        by_week: dict = {}
        for f in files:
            t = stamp(f)
            by_day[t.date()] = f            # yang terakhir per hari
            by_week[tuple(t.isocalendar()[:2])] = f
        keep |= set(by_day[d] for d in sorted(by_day)[-s.backup_keep_daily:])
        keep |= set(by_week[w] for w in sorted(by_week)[-s.backup_keep_weekly:])
        for f in files:
            if f not in keep:
                f.unlink()
                purged += 1
                with get_engine().begin() as c:
                    c.execute(text("UPDATE ops.backup_log SET status='PURGED' WHERE file_path=:p"), {"p": str(f)})
    return purged


@tracked_task("verify_backup")
def verify_latest_backup(run_id: int) -> dict:
    """Restore dump terbaru ke database sementara, cocokkan jumlah baris & pendapatan."""
    s = get_settings()
    dump = sorted((s.backup_dir / "db").glob("marcapada_dw_*.dump"))[-1]
    tmp_db = f"{s.db_name}_restore_test"
    admin = create_engine(s.dsn("admin").rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{tmp_db}"'))
        c.execute(text(f'CREATE DATABASE "{tmp_db}"'))
    t0 = time.perf_counter()
    _run_pg(["pg_restore", "-h", s.db_host, "-p", str(s.db_port), "-U", s.db_admin_user, "-d", tmp_db,
             "--no-owner", "--no-privileges", "-j", "2", str(dump)])
    secs = time.perf_counter() - t0
    q = "SELECT count(*), COALESCE(sum(revenue_idr),0) FROM dw.fact_sales"
    with get_engine().connect() as c:
        prod = tuple(c.execute(text(q)).one())
    rest_eng = create_engine(s.dsn("admin").rsplit("/", 1)[0] + f"/{tmp_db}")
    with rest_eng.connect() as c:
        rest = tuple(c.execute(text(q)).one())
    rest_eng.dispose()
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{tmp_db}"'))
    ok = prod == rest
    with get_engine().begin() as c:
        c.execute(text("UPDATE ops.backup_log SET status=:st, verified_at=now(), restore_seconds=:sec, note=:n "
                       "WHERE file_path=:p"),
                  {"st": "VERIFIED" if ok else "FAILED", "sec": round(secs, 2), "p": str(dump),
                   "n": f"prod={prod} restore={rest}"})
    if not ok:
        raise RuntimeError(f"Verifikasi backup gagal: produksi {prod} != restore {rest}")
    return {"rows_out": int(rest[0]), "message": f"restore {dump.name} {secs:.1f} dtk, {rest[0]} baris cocok"}
