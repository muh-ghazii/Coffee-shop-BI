"""DAG Airflow: pipeline harian Big Data Coffee Shop Marcapada (Kalimantan Selatan).

Jadwal  : setiap hari pukul 02:00 WITA (Asia/Makassar), setelah POS ketiga cabang
          selesai mengekspor transaksi hari sebelumnya.
Alur    : start_run -> extract (4 sumber paralel) -> profile_raw -> transform -> quality_gate
          -> load (staging -> dimensi -> fakta) -> dq_post_load -> publish_gold
          -> [ml (Minggu / force_ml) , backup -> verify_backup] -> end_run
Keandalan: retries=2 dengan exponential backoff, execution_timeout, SLA, callback
          sukses/gagal/retry ke ops.alert_log, status run di ops.pipeline_run.
"""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta

import pendulum
from airflow import DAG
from airflow.models.param import Param
from airflow.operators.python import PythonOperator, ShortCircuitOperator
from airflow.utils.task_group import TaskGroup
from airflow.utils.trigger_rule import TriggerRule

PROJECT = os.environ.get("MARCAPADA_HOME", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJECT, "src"))
os.environ.setdefault("MARCAPADA_HOME", PROJECT)
os.environ.setdefault("MARCAPADA_ENV_FILE", os.path.join(PROJECT, ".env"))

WITA = pendulum.timezone("Asia/Makassar")


# ------------------------------------------------------------------ callbacks
def _run_id(context) -> int | None:
    try:
        return context["ti"].xcom_pull(task_ids="start_run")
    except Exception:
        return None


def on_failure(context):
    from marcapada.ops import alert
    ti = context["ti"]
    alert("CRITICAL", f"[Airflow] Task {ti.task_id} GAGAL (try {ti.try_number}) pada DAG run {context['run_id']}: "
                      f"{context.get('exception')}", _run_id(context), "airflow")


def on_retry(context):
    from marcapada.ops import alert
    ti = context["ti"]
    alert("WARNING", f"[Airflow] Task {ti.task_id} akan dicoba ulang (try {ti.try_number}): {context.get('exception')}",
          _run_id(context), "airflow")


def on_success(context):
    import logging
    logging.getLogger("marcapada.airflow").info("Task %s sukses (run %s)", context["ti"].task_id, context["run_id"])


def sla_miss(dag, task_list, blocking_task_list, slas, blocking_tis):
    from marcapada.ops import alert
    alert("WARNING", f"[Airflow] SLA terlewati untuk task: {task_list}", None, "airflow-sla")


# ------------------------------------------------------------------ wrapper task
def _call(module: str, func: str, **kw):
    def runner(**context):
        import importlib
        mod = importlib.import_module(f"marcapada.{module}")
        run_id = context["ti"].xcom_pull(task_ids="start_run")
        res = getattr(mod, func)(run_id, attempt=context["ti"].try_number, **{
            k: (v(context) if callable(v) else v) for k, v in kw.items()})
        return (res or {}).get("message")
    return runner


def start_run(**context):
    from marcapada.ops import start_run as _start
    ld = context["data_interval_end"].in_timezone(WITA).date() - timedelta(days=1)
    return _start("airflow", context["run_id"], ld)


def end_run(**context):
    from marcapada.ops import finish_run
    run_id = context["ti"].xcom_pull(task_ids="start_run")
    failed = [t.task_id for t in context["dag_run"].get_task_instances() if t.state in ("failed", "upstream_failed")]
    status = "FAILED" if failed else None
    final = finish_run(run_id, status, f"task gagal di Airflow: {failed}" if failed else None)
    if failed:  # tandai DAG run gagal agar terlihat merah di UI Airflow
        from airflow.exceptions import AirflowFailException
        raise AirflowFailException(f"Run {run_id} FAILED; task gagal: {failed}")
    return final


def is_ml_day(**context) -> bool:
    ld = context["data_interval_end"].in_timezone(WITA)
    return bool(context["params"].get("force_ml")) or ld.day_of_week == pendulum.SUNDAY


def _weather_end(context) -> date:
    return context["data_interval_end"].in_timezone(WITA).date() - timedelta(days=1)


default_args = {
    "owner": "tim-data-marcapada",
    "retries": 2,
    "retry_delay": timedelta(minutes=1),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=10),
    "execution_timeout": timedelta(minutes=30),
    "sla": timedelta(hours=1),
    "on_failure_callback": on_failure,
    "on_retry_callback": on_retry,
    "on_success_callback": on_success,
}

with DAG(
    dag_id="marcapada_daily_pipeline",
    description="Source -> Ingestion -> Data Lake -> ETL -> DWH -> ML -> Dashboard (Coffee Shop Marcapada)",
    schedule="0 2 * * *",
    start_date=pendulum.datetime(2023, 1, 2, tz=WITA),
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    sla_miss_callback=sla_miss,
    params={"force_ml": Param(False, type="boolean", description="Jalankan ML walau bukan hari Minggu")},
    tags=["marcapada", "big-data", "kalsel", "uas"],
    doc_md=__doc__,
) as dag:
    t_start = PythonOperator(task_id="start_run", python_callable=start_run, retries=3)

    with TaskGroup("extract", tooltip="Data Sources -> Bronze") as g_extract:
        e_ref = PythonOperator(task_id="extract_reference", python_callable=_call("ingest", "ingest_reference"))
        e_pos = PythonOperator(task_id="extract_pos", python_callable=_call("ingest", "ingest_pos"))
        e_hol = PythonOperator(task_id="extract_holidays", python_callable=_call("ingest", "ingest_holidays"))
        e_wx = PythonOperator(task_id="extract_weather", python_callable=_call(
            "ingest", "ingest_weather", start=date(2023, 1, 1), end=_weather_end))

    t_profile = PythonOperator(task_id="profile_raw", python_callable=_call("quality", "profile_raw"))

    with TaskGroup("transform", tooltip="Bronze -> Silver") as g_transform:
        tr_ext = PythonOperator(task_id="transform_external", python_callable=_call("transform", "transform_external"))
        tr_sales = PythonOperator(task_id="transform_silver", python_callable=_call("transform", "transform_sales"))
        tr_ext >> tr_sales

    t_gate = PythonOperator(task_id="quality_gate", python_callable=_call("quality", "quality_gate"), retries=0)

    with TaskGroup("load", tooltip="Silver -> Staging -> DWH") as g_load:
        l_stg = PythonOperator(task_id="load_staging", python_callable=_call("load_dw", "load_staging"))
        l_dim = PythonOperator(task_id="load_dimensions", python_callable=_call("load_dw", "load_dimensions"))
        l_fact = PythonOperator(task_id="load_facts", python_callable=_call("load_dw", "load_facts"))
        l_stg >> l_dim >> l_fact

    t_post = PythonOperator(task_id="dq_post_load", python_callable=_call("quality", "post_load_checks"), retries=0)
    t_gold = PythonOperator(task_id="publish_gold", python_callable=_call("gold", "publish_gold"))

    t_mlday = ShortCircuitOperator(task_id="is_ml_day", python_callable=is_ml_day,
                                   ignore_downstream_trigger_rules=False)
    with TaskGroup("ml", tooltip="Machine Learning") as g_ml:
        m_fc = PythonOperator(task_id="ml_forecast", python_callable=_call("ml.forecast", "train_forecast"),
                              execution_timeout=timedelta(minutes=60))
        m_cl = PythonOperator(task_id="ml_cluster", python_callable=_call("ml.cluster", "run_clustering"))
        m_dr = PythonOperator(task_id="ml_drift", python_callable=_call("ml.drift", "run_drift"))
        m_fc >> [m_cl, m_dr]

    t_backup = PythonOperator(task_id="backup", python_callable=_call("backup", "run_backup"))
    t_verify = PythonOperator(task_id="verify_backup", python_callable=_call("backup", "verify_latest_backup"))
    t_end = PythonOperator(task_id="end_run", python_callable=end_run, trigger_rule=TriggerRule.ALL_DONE)

    t_start >> g_extract >> t_profile >> g_transform >> t_gate >> g_load >> t_post >> t_gold
    t_gold >> t_mlday >> g_ml >> t_end
    t_gold >> t_backup >> t_verify >> t_end
