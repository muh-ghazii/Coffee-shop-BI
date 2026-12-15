"""Abstraksi Data Lake (medallion): bronze / silver / gold / quarantine.

Backend:
  * local : folder datalake/ (default, dipakai saat pengembangan)
  * s3    : object storage S3-compatible (MinIO pada Docker Compose)

Struktur kunci (key) objek:
  bronze/pos/business_date=YYYY-MM-DD/store_id=N/<nama_berkas>.csv   (immutable)
  bronze/holiday/year=YYYY/holidays_<ts>.json
  bronze/weather/city=<kota>/weather_<start>_<end>_<ts>.json
  bronze/reference/store_master_<ts>.xlsx
  silver/sales/business_date=YYYY-MM-DD/part-<run>.parquet          (zstd)
  silver/weather/weather.parquet
  gold/<mart>.parquet
  quarantine/<run_id>/<berkas>
"""
from __future__ import annotations

import io
import shutil
from pathlib import Path
from typing import Iterable

import pandas as pd

from .config import get_settings


class LocalLake:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, key: str) -> Path:
        return self.root / key

    def put_bytes(self, key: str, data: bytes) -> str:
        p = self._p(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)  # tulis atomik
        return key

    def get_bytes(self, key: str) -> bytes:
        return self._p(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._p(key).exists()

    def list(self, prefix: str) -> list[str]:
        base = self._p(prefix)
        if not base.exists():
            return []
        if base.is_file():
            return [prefix]
        return sorted(str(p.relative_to(self.root)).replace("\\", "/")
                      for p in base.rglob("*") if p.is_file() and not p.name.endswith(".tmp"))

    def delete_prefix(self, prefix: str) -> None:
        p = self._p(prefix)
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()

    def size(self, prefix: str) -> int:
        return sum(self._p(k).stat().st_size for k in self.list(prefix))

    def uri(self, key: str) -> str:
        return f"file://{self._p(key)}"


class S3Lake:  # pragma: no cover - diuji dengan emulator S3 (moto) / MinIO
    def __init__(self, endpoint: str, bucket: str, access: str, secret: str):
        import boto3

        self.bucket = bucket
        self.s3 = boto3.client("s3", endpoint_url=endpoint, aws_access_key_id=access,
                               aws_secret_access_key=secret, region_name="us-east-1")
        try:
            self.s3.head_bucket(Bucket=bucket)
        except Exception:
            self.s3.create_bucket(Bucket=bucket)

    def put_bytes(self, key: str, data: bytes) -> str:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data)
        return key

    def get_bytes(self, key: str) -> bytes:
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def exists(self, key: str) -> bool:
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def list(self, prefix: str) -> list[str]:
        keys: list[str] = []
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            keys += [o["Key"] for o in page.get("Contents", [])]
        return sorted(keys)

    def delete_prefix(self, prefix: str) -> None:
        for k in self.list(prefix):
            self.s3.delete_object(Bucket=self.bucket, Key=k)

    def size(self, prefix: str) -> int:
        total = 0
        for page in self.s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            total += sum(o["Size"] for o in page.get("Contents", []))
        return total

    def uri(self, key: str) -> str:
        return f"s3://{self.bucket}/{key}"


_LAKE = None


def get_lake():
    global _LAKE
    if _LAKE is None:
        s = get_settings()
        if s.storage_backend == "s3":
            _LAKE = S3Lake(s.s3_endpoint, s.s3_bucket, s.s3_access_key, s.s3_secret_key)
        else:
            _LAKE = LocalLake(s.lake_root)
    return _LAKE


def reset_lake() -> None:
    global _LAKE
    _LAKE = None


# ---------------------------------------------------------------- helper parquet
def write_parquet(key: str, df: pd.DataFrame) -> str:
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, compression="zstd")
    return get_lake().put_bytes(key, buf.getvalue())


def read_parquet(keys: Iterable[str]) -> pd.DataFrame:
    lake = get_lake()
    frames = [pd.read_parquet(io.BytesIO(lake.get_bytes(k))) for k in keys]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
