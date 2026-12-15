"""Koneksi database dengan retry (menangani database terputus sementara)."""
from __future__ import annotations

import io
import logging
import time
from contextlib import contextmanager

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError

from .config import get_settings

log = logging.getLogger("marcapada.db")
_ENGINES: dict[str, Engine] = {}


def get_engine(role: str = "etl", retries: int = 3, backoff_s: float = 2.0) -> Engine:
    """Buat engine dan uji koneksi; percobaan ulang eksponensial bila DB belum siap."""
    if role in _ENGINES:
        return _ENGINES[role]
    s = get_settings()
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            eng = create_engine(s.dsn(role), pool_pre_ping=True, future=True)
            with eng.connect() as c:
                c.execute(text("select 1"))
            _ENGINES[role] = eng
            return eng
        except OperationalError as exc:  # DB down / jaringan putus
            last = exc
            wait = backoff_s * (2 ** (attempt - 1))
            log.warning("Koneksi DB (%s) gagal percobaan %d/%d: %s; tunggu %.1fs",
                        role, attempt, retries, str(exc).splitlines()[0], wait)
            time.sleep(wait)
    raise ConnectionError(f"Database tidak dapat dihubungi setelah {retries} percobaan: {last}")


def reset_engines() -> None:
    for e in _ENGINES.values():
        e.dispose()
    _ENGINES.clear()


@contextmanager
def transaction(role: str = "etl"):
    """Transaksi atomik: COMMIT bila sukses, ROLLBACK bila ada exception."""
    eng = get_engine(role)
    with eng.begin() as conn:
        yield conn


def read_sql(sql: str, role: str = "etl", params: dict | None = None) -> pd.DataFrame:
    with get_engine(role).connect() as c:
        return pd.read_sql(text(sql), c, params=params or {})


def copy_dataframe(conn, df: pd.DataFrame, table: str, columns: list[str]) -> int:
    """Bulk load cepat memakai COPY FROM STDIN (PostgreSQL)."""
    if df.empty:
        return 0
    buf = io.StringIO()
    df[columns].to_csv(buf, index=False, header=False, na_rep="\\N")
    buf.seek(0)
    raw = conn.connection.dbapi_connection if hasattr(conn.connection, "dbapi_connection") else conn.connection
    with raw.cursor() as cur:
        cur.copy_expert(
            f"COPY {table} ({', '.join(columns)}) FROM STDIN WITH (FORMAT csv, NULL '\\N')", buf)
    return len(df)
