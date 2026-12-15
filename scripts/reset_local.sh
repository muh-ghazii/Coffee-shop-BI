#!/usr/bin/env bash
# Hapus seluruh state lokal (lake, landing, backup, log, metrik) lalu inisialisasi ulang DWH.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf datalake/* data/landing/* backups/* logs/* reports/metrics/* models/* 2>/dev/null || true
PYTHONPATH=src python -m marcapada.cli init-db --reset
