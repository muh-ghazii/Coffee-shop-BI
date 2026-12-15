"""Jalankan query validasi DWH + uji hak akses (governance) dan simpan hasilnya sebagai bukti.

Hasil: reports/evidence/validation_queries.txt dan reports/evidence/governance_check.json
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("MARCAPADA_HOME", str(ROOT))

import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from marcapada.db import get_engine  # noqa: E402


def main():
    sql = (ROOT / "sql/validation_queries.sql").read_text(encoding="utf-8")
    stmts = [s.strip() for s in sql.split(";") if s.strip() and not all(
        ln.strip().startswith("--") or not ln.strip() for ln in s.strip().splitlines())]
    out = []
    pd.set_option("display.width", 200)
    with get_engine("admin").connect() as c:
        for st in stmts:
            title = [ln for ln in st.splitlines() if ln.strip().startswith("--")]
            df = pd.read_sql(text(st), c)
            out.append("\n".join(title) + "\n" + df.to_string(index=False) + "\n")
    src = pd.read_csv(ROOT / "data/source/pos_marcapada_2023H1.csv")
    out.append(f"-- V05b total sumber POS (qty x unit_price) = {round((src.transaction_qty * src.unit_price).sum()):,}")
    (ROOT / "reports/evidence/validation_queries.txt").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))

    tests = [("bi_reader", "SELECT count(*) FROM mart.sales_daily_store", True),
             ("bi_reader", "SELECT count(*) FROM ops.file_manifest", False),
             ("bi_reader", "INSERT INTO ops.alert_log(severity,message) VALUES ('INFO','uji')", False),
             ("bi_reader", "DELETE FROM dw.fact_sales WHERE false", False),
             ("ml_user", "SELECT count(*) FROM dw.fact_sales", True),
             ("ml_user", "UPDATE dw.fact_sales SET quantity = quantity WHERE false", False),
             ("ml_user", "SELECT count(*) FROM ml.model_registry", True),
             ("etl_user", "SELECT count(*) FROM dw.fact_sales", True),
             ("etl_user", "DELETE FROM ml.model_registry WHERE false", False)]
    role = {"bi_reader": "bi", "ml_user": "ml", "etl_user": "etl"}
    res = []
    for user, q, expect in tests:
        try:
            with get_engine(role[user]).begin() as c:
                c.execute(text(q))
            got = True
        except Exception as exc:
            got = False
            err = str(exc.orig).splitlines()[0] if hasattr(exc, "orig") else str(exc)
        res.append({"role": user, "perintah": q, "diharapkan": "DIIZINKAN" if expect else "DITOLAK",
                    "hasil": "DIIZINKAN" if got else f"DITOLAK ({err})", "sesuai": got == expect})
    (ROOT / "reports/evidence/governance_check.json").write_text(json.dumps(res, indent=2, ensure_ascii=False))
    for r in res:
        print(r["sesuai"], r["role"], r["perintah"][:60], "->", r["hasil"][:70])


if __name__ == "__main__":
    main()
