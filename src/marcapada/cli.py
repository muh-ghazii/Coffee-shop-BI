"""Antarmuka baris perintah.

Contoh:
  python -m marcapada.cli init-db [--reset]
  python -m marcapada.cli export-pos --start 2023-01-01 --end 2023-05-31
  python -m marcapada.cli run --logical-date 2023-05-31 [--ml] [--no-backup]
  python -m marcapada.cli ml
  python -m marcapada.cli backup
  python -m marcapada.cli verify-split
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from .ops import setup_logging


def _d(s: str) -> date:
    return date.fromisoformat(s)


def main(argv: list[str] | None = None) -> int:
    setup_logging()
    p = argparse.ArgumentParser(prog="marcapada")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("init-db"); a.add_argument("--reset", action="store_true")
    a = sub.add_parser("export-pos"); a.add_argument("--start", type=_d, default=date(2023, 1, 1)); a.add_argument("--end", type=_d, default=date(2023, 6, 30))
    a = sub.add_parser("run"); a.add_argument("--logical-date", type=_d, default=date(2023, 6, 30)); a.add_argument("--ml", action="store_true"); a.add_argument("--no-backup", action="store_true")
    sub.add_parser("ml")
    sub.add_parser("backup")
    sub.add_parser("verify-split")
    args = p.parse_args(argv)

    if args.cmd == "init-db":
        from .init_db import init_database
        init_database(reset=args.reset)
    elif args.cmd == "export-pos":
        from .sources.pos_export import export_daily
        export_daily(args.start, args.end)
    elif args.cmd == "run":
        from .pipeline import run_pipeline
        status = run_pipeline("cli", args.logical_date, with_ml=args.ml, with_backup=not args.no_backup)
        print(f"STATUS: {status}")
        return 0 if status in ("SUCCESS", "DEGRADED", "SKIPPED") else 1
    elif args.cmd == "ml":
        from .ml import cluster, drift, forecast
        from .ops import finish_run, start_run
        rid = start_run("cli-ml")
        try:
            forecast.train_forecast(rid); cluster.run_clustering(rid); drift.run_drift(rid)
        finally:
            print("STATUS:", finish_run(rid))
    elif args.cmd == "backup":
        from .backup import run_backup, verify_latest_backup
        from .ops import finish_run, start_run
        rid = start_run("cli-backup")
        try:
            run_backup(rid); verify_latest_backup(rid)
        finally:
            print("STATUS:", finish_run(rid))
    elif args.cmd == "verify-split":
        from .sources.pos_export import verify_split
        print(json.dumps(verify_split(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
