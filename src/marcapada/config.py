"""Konfigurasi terpusat platform Big Data Coffee Shop Marcapada.

Semua nilai dibaca dari environment variable (berkas .env). Credential asli
TIDAK disimpan di repositori; lihat .env.example.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # python-dotenv opsional
    from dotenv import load_dotenv

    load_dotenv(os.environ.get("MARCAPADA_ENV_FILE", ".env"), override=False)
except Exception:  # pragma: no cover
    pass

PROJECT_ROOT = Path(os.environ.get("MARCAPADA_HOME", Path(__file__).resolve().parents[2]))


def _env(name: str, default: str | None = None) -> str:
    val = os.environ.get(name, default)
    if val is None:
        raise RuntimeError(f"Environment variable {name} wajib diisi (lihat .env.example)")
    return val


def _path(name: str, default: str) -> Path:
    p = Path(_env(name, default))
    return p if p.is_absolute() else (PROJECT_ROOT / p)


@dataclass(frozen=True)
class Settings:
    # --- Database / Data Warehouse ---
    db_host: str = field(default_factory=lambda: _env("DB_HOST", "localhost"))
    db_port: int = field(default_factory=lambda: int(_env("DB_PORT", "5432")))
    db_name: str = field(default_factory=lambda: _env("DB_NAME", "marcapada_dw"))
    db_admin_user: str = field(default_factory=lambda: _env("DB_ADMIN_USER", "postgres"))
    db_admin_password: str = field(default_factory=lambda: _env("DB_ADMIN_PASSWORD", ""))
    etl_user: str = field(default_factory=lambda: _env("ETL_DB_USER", "etl_user"))
    etl_password: str = field(default_factory=lambda: _env("ETL_DB_PASSWORD", "ganti_password_etl"))
    ml_user: str = field(default_factory=lambda: _env("ML_DB_USER", "ml_user"))
    ml_password: str = field(default_factory=lambda: _env("ML_DB_PASSWORD", "ganti_password_ml"))
    bi_user: str = field(default_factory=lambda: _env("BI_DB_USER", "bi_reader"))
    bi_password: str = field(default_factory=lambda: _env("BI_DB_PASSWORD", "ganti_password_bi"))

    # --- Lokasi berkas ---
    source_csv: Path = field(default_factory=lambda: _path("SOURCE_CSV", "data/source/pos_marcapada_2023H1.csv"))
    landing_dir: Path = field(default_factory=lambda: _path("LANDING_DIR", "data/landing"))
    reference_dir: Path = field(default_factory=lambda: _path("REFERENCE_DIR", "data/reference"))
    lake_root: Path = field(default_factory=lambda: _path("DATA_LAKE_ROOT", "datalake"))
    backup_dir: Path = field(default_factory=lambda: _path("BACKUP_DIR", "backups"))
    log_dir: Path = field(default_factory=lambda: _path("LOG_DIR", "logs"))
    reports_dir: Path = field(default_factory=lambda: _path("REPORTS_DIR", "reports"))

    # --- Object storage (opsional, MinIO/S3) ---
    storage_backend: str = field(default_factory=lambda: _env("STORAGE_BACKEND", "local"))
    s3_endpoint: str = field(default_factory=lambda: _env("S3_ENDPOINT_URL", "http://localhost:9000"))
    s3_bucket: str = field(default_factory=lambda: _env("S3_BUCKET", "marcapada-lake"))
    s3_access_key: str = field(default_factory=lambda: _env("S3_ACCESS_KEY", "minioadmin"))
    s3_secret_key: str = field(default_factory=lambda: _env("S3_SECRET_KEY", "minioadmin"))

    # --- Aturan bisnis ---
    idr_rounding: int = field(default_factory=lambda: int(_env("IDR_ROUNDING", "100")))
    timezone: str = field(default_factory=lambda: _env("TIMEZONE", "Asia/Makassar"))
    quality_gate_max_invalid_pct: float = field(
        default_factory=lambda: float(_env("QUALITY_GATE_MAX_INVALID_PCT", "5.0")))

    # --- API eksternal ---
    weather_api_url: str = field(default_factory=lambda: _env(
        "WEATHER_API_URL", "https://archive-api.open-meteo.com/v1/archive"))
    weather_required: bool = field(default_factory=lambda: _env("WEATHER_REQUIRED", "false").lower() == "true")
    http_timeout_s: int = field(default_factory=lambda: int(_env("HTTP_TIMEOUT_S", "20")))
    http_max_retries: int = field(default_factory=lambda: int(_env("HTTP_MAX_RETRIES", "3")))

    # --- Backup ---
    backup_keep_daily: int = field(default_factory=lambda: int(_env("BACKUP_KEEP_DAILY", "7")))
    backup_keep_weekly: int = field(default_factory=lambda: int(_env("BACKUP_KEEP_WEEKLY", "4")))

    def dsn(self, role: str = "etl") -> str:
        user, pwd = {
            "admin": (self.db_admin_user, self.db_admin_password),
            "etl": (self.etl_user, self.etl_password),
            "ml": (self.ml_user, self.ml_password),
            "bi": (self.bi_user, self.bi_password),
        }[role]
        auth = f"{user}:{pwd}" if pwd else user
        return f"postgresql+psycopg2://{auth}@{self.db_host}:{self.db_port}/{self.db_name}"


def get_settings() -> Settings:
    return Settings()
