"""Logging, pencatatan status run/task, alert, dan lineage (monitoring pipeline)."""
from __future__ import annotations

import functools
import json
import logging
import sys
import time
import traceback
from datetime import date
from typing import Any, Callable

from sqlalchemy import text

from .config import get_settings
from .db import get_engine

_LOG_READY = False


def setup_logging(name: str = "marcapada") -> logging.Logger:
    """Log ke konsol + berkas logs/pipeline.log (format seragam, zona WITA di level OS)."""
    global _LOG_READY
    logger = logging.getLogger("marcapada")
    if not _LOG_READY:
        s = get_settings()
        s.log_dir.mkdir(parents=True, exist_ok=True)
        fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
                                "%Y-%m-%d %H:%M:%S")
        fh = logging.FileHandler(s.log_dir / "pipeline.log", encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        logger.handlers[:] = [fh, sh]
        logger.setLevel(logging.INFO)
        logger.propagate = False
        _LOG_READY = True
    return logging.getLogger(name)


log = setup_logging("marcapada.ops")


# ------------------------------------------------------------------ pipeline run
def start_run(trigger: str = "cli", dag_run_id: str | None = None,
              logical_date: date | None = None) -> int:
    with get_engine().begin() as c:
        run_id = c.execute(text(
            "INSERT INTO ops.pipeline_run(dag_run_id, logical_date, trigger_type) "
            "VALUES (:d, :ld, :t) RETURNING run_id"),
            {"d": dag_run_id, "ld": logical_date, "t": trigger}).scalar_one()
    log.info("=== RUN %s dimulai (trigger=%s, dag_run=%s, logical_date=%s)",
             run_id, trigger, dag_run_id, logical_date)
    return int(run_id)


def finish_run(run_id: int, status: str | None = None, message: str | None = None) -> str:
    """Tentukan status akhir: FAILED bila ada task gagal, DEGRADED bila ada task degraded."""
    with get_engine().begin() as c:
        if status is None:
            rows = c.execute(text("SELECT status FROM ops.task_log WHERE run_id=:r"),
                             {"r": run_id}).scalars().all()
            if "FAILED" in rows:
                status = "FAILED"
            elif "DEGRADED" in rows:
                status = "DEGRADED"
            elif rows and all(r == "SKIPPED" for r in rows):
                status = "SKIPPED"
            else:
                status = "SUCCESS"
        c.execute(text(
            "UPDATE ops.pipeline_run SET status=:s, finished_at=now(), message=COALESCE(:m, message),"
            " rows_ingested=(SELECT COALESCE(SUM(row_count),0) FROM ops.file_manifest"
            "                WHERE run_id=:r AND source_system='pos'),"
            " rows_loaded=(SELECT COUNT(*) FROM dw.fact_sales WHERE load_run_id=:r)"
            " WHERE run_id=:r"), {"s": status, "m": message, "r": run_id})
    log.info("=== RUN %s selesai dengan status %s %s", run_id, status, message or "")
    return status


def alert(severity: str, message: str, run_id: int | None = None, source: str = "pipeline") -> None:
    """Callback/notifikasi: dicatat ke ops.alert_log + log. Kanal lain (email/Telegram)
    dapat ditambahkan di sini tanpa mengubah pemanggil."""
    lvl = {"INFO": logging.INFO, "WARNING": logging.WARNING, "CRITICAL": logging.CRITICAL}[severity]
    log.log(lvl, "[ALERT %s] %s", severity, message)
    try:
        with get_engine().begin() as c:
            c.execute(text("INSERT INTO ops.alert_log(run_id, severity, source, message) "
                           "VALUES (:r,:s,:src,:m)"),
                      {"r": run_id, "s": severity, "src": source, "m": message[:4000]})
    except Exception as exc:  # alert tidak boleh menggagalkan pipeline
        log.error("Gagal menulis alert ke DB: %s", exc)


def record_lineage(run_id: int, source: str, target: str, transformation: str, rows: int) -> None:
    with get_engine().begin() as c:
        c.execute(text("INSERT INTO ops.lineage(run_id, source_asset, target_asset, transformation, row_count)"
                       " VALUES (:r,:s,:t,:x,:n)"),
                  {"r": run_id, "s": source, "t": target, "x": transformation, "n": int(rows)})


class TaskDegraded(Exception):
    """Task gagal tetapi tidak kritis (mis. API cuaca opsional). Run tetap lanjut."""


class QualityGateFailed(Exception):
    """Data tidak memenuhi ambang kualitas: load ke DWH dihentikan."""


def tracked_task(name: str) -> Callable:
    """Decorator: catat mulai/selesai/durasi/status task ke ops.task_log.

    Fungsi yang dibungkus menerima run_id sebagai argumen pertama dan
    mengembalikan dict (boleh memuat rows_in/rows_out/message).
    """
    def deco(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(run_id: int, *args: Any, attempt: int = 1, **kwargs: Any) -> dict:
            t0 = time.perf_counter()
            with get_engine().begin() as c:
                tid = c.execute(text(
                    "INSERT INTO ops.task_log(run_id, task_name, attempt, status) "
                    "VALUES (:r,:n,:a,'RUNNING') RETURNING task_log_id"),
                    {"r": run_id, "n": name, "a": attempt}).scalar_one()
            log.info("[%s] mulai (run=%s, attempt=%s)", name, run_id, attempt)
            status, msg, result = "SUCCESS", None, {}
            try:
                result = fn(run_id, *args, **kwargs) or {}
                msg = result.get("message")
                if result.get("skipped"):
                    status = "SKIPPED"
                return result
            except TaskDegraded as exc:
                status, msg = "DEGRADED", str(exc)
                alert("WARNING", f"Task {name} DEGRADED: {exc}", run_id, name)
                result = {"degraded": True, "message": msg}
                return result
            except Exception as exc:
                status = "FAILED"
                msg = f"{type(exc).__name__}: {exc}"
                log.error("[%s] GAGAL: %s\n%s", name, msg, traceback.format_exc(limit=3))
                alert("CRITICAL", f"Task {name} GAGAL: {msg}", run_id, name)
                raise
            finally:
                dur = time.perf_counter() - t0
                with get_engine().begin() as c:
                    c.execute(text(
                        "UPDATE ops.task_log SET status=:s, finished_at=now(), duration_s=:d,"
                        " rows_in=:ri, rows_out=:ro, message=:m WHERE task_log_id=:id"),
                        {"s": status, "d": round(dur, 3), "ri": result.get("rows_in"),
                         "ro": result.get("rows_out"), "m": (msg or "")[:4000], "id": tid})
                log.info("[%s] %s dalam %.2f dtk | in=%s out=%s %s", name, status, dur,
                         result.get("rows_in"), result.get("rows_out"),
                         ("| " + msg) if msg else "")
        return wrapper
    return deco


def to_json(obj: Any) -> str:
    return json.dumps(obj, default=str, ensure_ascii=False)
