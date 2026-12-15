"""Data Ingestion: Data Sources -> Data Lake (bronze / raw zone).

Prinsip:
* bronze immutable: isi berkas disimpan byte-per-byte sama dengan sumber
* idempoten: checksum SHA-256 dicatat di ops.file_manifest; berkas yang isinya
  sudah pernah diingest ditandai DUPLICATE dan tidak diproses ulang
* berkas rusak (header salah / tidak dapat dibaca) -> quarantine/, status QUARANTINED
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
import shutil
from datetime import date, datetime

import pandas as pd
from sqlalchemy import text

from .config import get_settings
from .db import get_engine
from .lake import get_lake
from .standardize import STORE_CODE_BY_SRC
from .ops import TaskDegraded, record_lineage, tracked_task
from .sources.external import build_holiday_payload, fetch_weather
from .sources.pos_export import EXPECTED_COLUMNS

log = logging.getLogger("marcapada.ingest")
POS_NAME = re.compile(r"^POS_(?P<code>[A-Z]{3})_(?P<d>\d{8})\.csv$")
SRC_BY_CODE = {v: k for k, v in STORE_CODE_BY_SRC.items()}


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _ts() -> str:
    return datetime.now().strftime("%Y%m%dT%H%M%S")


def _manifest_exists(conn, source: str, sha: str) -> bool:
    return conn.execute(text("SELECT 1 FROM ops.file_manifest WHERE source_system=:s AND sha256=:h "
                             "AND status<>'DUPLICATE' LIMIT 1"), {"s": source, "h": sha}).first() is not None


@tracked_task("extract_pos")
def ingest_pos(run_id: int) -> dict:
    """Ambil semua berkas POS baru di landing/pos -> bronze/pos/... (partisi tanggal & cabang)."""
    s = get_settings()
    lake = get_lake()
    landing = s.landing_dir / "pos"
    archive = s.landing_dir / "_archive"
    archive.mkdir(parents=True, exist_ok=True)
    files = sorted(landing.glob("*.csv"))
    new = dup = bad = rows = 0
    eng = get_engine()
    for f in files:
        data = f.read_bytes()
        sha = sha256_bytes(data)
        m = POS_NAME.match(f.name)
        with eng.begin() as c:
            if _manifest_exists(c, "pos", sha):
                c.execute(text("INSERT INTO ops.file_manifest(source_system,file_name,bronze_key,sha256,size_bytes,"
                               "status,run_id,note) VALUES ('pos',:n,'-',:h,:sz,'DUPLICATE',:r,"
                               "'isi berkas identik dengan berkas yang sudah diingest')"),
                          {"n": f.name, "h": sha, "sz": len(data), "r": run_id})
                dup += 1
                shutil.move(str(f), archive / f.name)
                continue
            problem = None
            df = None
            if not m:
                problem = "nama berkas tidak sesuai pola POS_<KODE>_<YYYYMMDD>.csv"
            else:
                try:
                    df = pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False)
                    if list(df.columns) != EXPECTED_COLUMNS:
                        problem = f"header tidak sesuai skema POS: {list(df.columns)[:5]}..."
                except Exception as exc:  # berkas corrupt / encoding rusak
                    problem = f"berkas tidak dapat dibaca: {type(exc).__name__}: {exc}"
            if problem:
                qkey = lake.put_bytes(f"quarantine/run_{run_id}/{f.name}", data)
                c.execute(text("INSERT INTO ops.file_manifest(source_system,file_name,bronze_key,sha256,size_bytes,"
                               "status,run_id,note) VALUES ('pos',:n,:k,:h,:sz,'QUARANTINED',:r,:note)"),
                          {"n": f.name, "k": qkey, "h": sha, "sz": len(data), "r": run_id, "note": problem})
                log.warning("Berkas %s dikarantina: %s", f.name, problem)
                bad += 1
                shutil.move(str(f), archive / f.name)
                continue
            bdate = datetime.strptime(m["d"], "%Y%m%d").date()
            sid = SRC_BY_CODE.get(m["code"])
            key = f"bronze/pos/business_date={bdate}/store_id={sid}/{f.name}"
            lake.put_bytes(key, data)
            c.execute(text("INSERT INTO ops.file_manifest(source_system,file_name,bronze_key,sha256,size_bytes,"
                           "row_count,business_date,store_id_src,status,run_id) "
                           "VALUES ('pos',:n,:k,:h,:sz,:rc,:bd,:sid,'INGESTED',:r)"),
                      {"n": f.name, "k": key, "h": sha, "sz": len(data), "rc": len(df), "bd": bdate,
                       "sid": sid, "r": run_id})
        shutil.move(str(f), archive / f.name)
        new += 1
        rows += len(df)
    if new:
        record_lineage(run_id, "landing/pos/*.csv (ekspor POS cabang)", "bronze/pos", "copy immutable + checksum", rows)
    return {"rows_in": len(files), "rows_out": rows,
            "message": f"{new} berkas baru, {dup} duplikat, {bad} dikarantina, {rows} baris"}


@tracked_task("extract_holidays")
def ingest_holidays(run_id: int, years: list[int] | None = None) -> dict:
    years = years or [2023]
    payload = build_holiday_payload(years)
    sha = sha256_bytes(payload)
    key = f"bronze/holiday/year={'-'.join(map(str, years))}/holidays_{_ts()}.json"
    get_lake().put_bytes(key, payload)
    with get_engine().begin() as c:
        if not _manifest_exists(c, "holiday", sha):
            c.execute(text("INSERT INTO ops.file_manifest(source_system,file_name,bronze_key,sha256,size_bytes,"
                           "status,run_id) VALUES ('holiday',:n,:k,:h,:sz,'INGESTED',:r)"),
                      {"n": key.rsplit('/', 1)[-1], "k": key, "h": sha, "sz": len(payload), "r": run_id})
    record_lineage(run_id, "python-holidays(ID)+cuti_bersama.csv+ramadan.csv", key, "snapshot JSON", 1)
    return {"rows_out": 1, "message": key}


@tracked_task("extract_weather")
def ingest_weather(run_id: int, start: date, end: date, url: str | None = None) -> dict:
    """Panggil API cuaca untuk tiap kota cabang. Gagal -> DEGRADED (sumber opsional),
    kecuali WEATHER_REQUIRED=true -> FAILED."""
    s = get_settings()
    stores = pd.read_excel(s.reference_dir / "store_master.xlsx")
    # incremental: hanya minta tanggal yang belum ada di silver (hemat kuota API)
    lake = get_lake()
    if lake.exists("silver/weather/weather_daily.parquet") and url is None:
        from .lake import read_parquet
        have = read_parquet(["silver/weather/weather_daily.parquet"])
        last = pd.to_datetime(have["weather_date"]).max().date()
        if last >= end and have["city"].nunique() == len(stores):
            return {"rows_out": 0, "skipped": True, "message": f"cuaca sudah lengkap s.d. {last}"}
        start = max(start, last + pd.Timedelta(days=1).to_pytimedelta())
    ok, failed = [], []
    for _, st in stores.iterrows():
        try:
            raw = fetch_weather(st.city, float(st.latitude), float(st.longitude), start, end, url=url)
        except Exception as exc:
            failed.append(f"{st.city}: {exc}")
            continue
        key = f"bronze/weather/city={st.city}/weather_{start}_{end}_{_ts()}.json"
        get_lake().put_bytes(key, raw)
        h = sha256_bytes(raw)
        with get_engine().begin() as c:
            if not _manifest_exists(c, "weather", h):
                c.execute(text("INSERT INTO ops.file_manifest(source_system,file_name,bronze_key,sha256,size_bytes,"
                               "status,run_id) VALUES ('weather',:n,:k,:h,:sz,'INGESTED',:r)"),
                          {"n": key.rsplit('/', 1)[-1], "k": key, "h": h, "sz": len(raw), "r": run_id})
        ok.append(st.city)
    if ok:
        record_lineage(run_id, "Open-Meteo Historical Weather API", "bronze/weather", "HTTP GET JSON", len(ok))
    if failed:
        msg = f"cuaca gagal untuk {len(failed)} kota: " + " | ".join(failed)
        if s.weather_required:
            raise RuntimeError(msg)
        raise TaskDegraded(msg + " (dilanjutkan tanpa cuaca baru; data cuaca terakhir tetap dipakai)")
    return {"rows_out": len(ok), "message": f"cuaca {start}..{end} untuk {', '.join(ok)}"}


@tracked_task("extract_reference")
def ingest_reference(run_id: int) -> dict:
    s = get_settings()
    src = s.reference_dir / "store_master.xlsx"
    data = src.read_bytes()
    sha = sha256_bytes(data)
    with get_engine().begin() as c:
        if _manifest_exists(c, "reference", sha):
            return {"rows_out": 0, "message": "store_master tidak berubah (checksum sama)"}
        key = f"bronze/reference/store_master_{_ts()}.xlsx"
        get_lake().put_bytes(key, data)
        c.execute(text("INSERT INTO ops.file_manifest(source_system,file_name,bronze_key,sha256,size_bytes,"
                       "row_count,status,run_id) VALUES ('reference','store_master.xlsx',:k,:h,:sz,:rc,'INGESTED',:r)"),
                  {"k": key, "h": sha, "sz": len(data), "rc": len(pd.read_excel(src)), "r": run_id})
    record_lineage(run_id, "data/reference/store_master.xlsx (master cabang)", key, "copy immutable", 3)
    return {"rows_out": 1, "message": key}


@tracked_task("register_bronze")
def register_bronze_pos(run_id: int) -> dict:
    """Disaster recovery / reprocessing: daftarkan ulang berkas bronze yang sudah ada di lake
    (mis. hasil restore arsip bronze) ke ops.file_manifest agar diproses ulang ke DWH baru."""
    lake = get_lake()
    n = rows = 0
    for key in lake.list("bronze/pos"):
        data = lake.get_bytes(key)
        sha = sha256_bytes(data)
        fname = key.rsplit("/", 1)[-1]
        m = POS_NAME.match(fname)
        if not m:
            continue
        with get_engine().begin() as c:
            if _manifest_exists(c, "pos", sha):
                continue
            rc = data.count(b"\n") - 1
            c.execute(text("INSERT INTO ops.file_manifest(source_system,file_name,bronze_key,sha256,size_bytes,"
                           "row_count,business_date,store_id_src,status,run_id,note) VALUES ('pos',:n,:k,:h,:sz,:rc,"
                           ":bd,:sid,'INGESTED',:r,'didaftarkan ulang dari bronze (reprocess)')"),
                      {"n": fname, "k": key, "h": sha, "sz": len(data), "rc": rc,
                       "bd": datetime.strptime(m["d"], "%Y%m%d").date(), "sid": SRC_BY_CODE.get(m["code"]), "r": run_id})
        n += 1
        rows += rc
    return {"rows_out": rows, "message": f"{n} berkas bronze didaftarkan ulang ({rows} baris)"}
