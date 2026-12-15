"""Gold layer: ekspor data mart terkurasi ke Parquet (untuk analis/BI eksternal)."""
from __future__ import annotations

from .db import read_sql
from .lake import write_parquet
from .ops import record_lineage, tracked_task

MARTS = {
    "sales_daily_store": "SELECT * FROM mart.sales_daily_store",
    "hourly_store": "SELECT * FROM mart.hourly_store",
    "product_daily": "SELECT * FROM mart.product_daily",
}


@tracked_task("publish_gold")
def publish_gold(run_id: int) -> dict:
    total = 0
    for name, sql in MARTS.items():
        df = read_sql(sql)
        write_parquet(f"gold/{name}.parquet", df)
        record_lineage(run_id, f"mart.{name}", f"gold/{name}.parquet", "export parquet zstd", len(df))
        total += len(df)
    return {"rows_out": total, "message": f"{len(MARTS)} mart diekspor ({total} baris)"}
