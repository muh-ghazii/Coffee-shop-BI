"""Rangkaian pipeline end-to-end (dipakai CLI; DAG Airflow memanggil fungsi yang sama per task)."""
from __future__ import annotations

import logging
from datetime import date

from . import backup, gold, ingest, load_dw, quality, transform
from .ops import QualityGateFailed, finish_run, setup_logging, start_run

log = setup_logging("marcapada.pipeline")

WEATHER_START = date(2023, 1, 1)


def run_pipeline(trigger: str = "cli", logical_date: date | None = None, weather_end: date | None = None,
                 with_ml: bool = False, with_backup: bool = True, dag_run_id: str | None = None) -> str:
    run_id = start_run(trigger, dag_run_id, logical_date)
    try:
        ingest.ingest_reference(run_id)
        ingest.ingest_pos(run_id)
        ingest.ingest_holidays(run_id, years=[2023])
        ingest.ingest_weather(run_id, WEATHER_START, weather_end or logical_date or date(2023, 6, 30))
        quality.profile_raw(run_id)
        transform.transform_external(run_id)
        transform.transform_sales(run_id)
        quality.quality_gate(run_id)
        load_dw.load_staging(run_id)
        load_dw.load_dimensions(run_id)
        load_dw.load_facts(run_id)
        quality.post_load_checks(run_id)
        gold.publish_gold(run_id)
        if with_ml:
            from .ml import cluster, drift, forecast
            forecast.train_forecast(run_id)
            cluster.run_clustering(run_id)
            drift.run_drift(run_id)
        if with_backup:
            backup.run_backup(run_id)
            backup.verify_latest_backup(run_id)
        return finish_run(run_id)
    except QualityGateFailed as exc:
        return finish_run(run_id, "FAILED", f"Quality gate: {exc}")
    except Exception as exc:
        log.exception("Pipeline gagal")
        return finish_run(run_id, "FAILED", f"{type(exc).__name__}: {exc}")
