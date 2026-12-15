#!/usr/bin/env bash
# Lingkungan Airflow lokal (tanpa Docker). Pakai: source scripts/airflow_env.sh
export MARCAPADA_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export AIRFLOW_HOME="${AIRFLOW_HOME:-$MARCAPADA_HOME/.airflow}"
export AIRFLOW__CORE__DAGS_FOLDER="$MARCAPADA_HOME/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__EXECUTOR=LocalExecutor
export AIRFLOW__CORE__DEFAULT_TIMEZONE=Asia/Makassar
export AIRFLOW__WEBSERVER__DEFAULT_UI_TIMEZONE=Asia/Makassar
export AIRFLOW__DATABASE__SQL_ALCHEMY_CONN="${AIRFLOW_DB_CONN:-postgresql+psycopg2://postgres@localhost:5432/airflow_meta}"
export PYTHONPATH="$MARCAPADA_HOME/src:$PYTHONPATH"
