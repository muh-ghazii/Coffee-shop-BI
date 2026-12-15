"""Sumber data eksternal: kalender hari libur Indonesia dan cuaca (API Open-Meteo).

* Hari libur nasional  : pustaka python-holidays (kode negara ID)
* Cuti bersama 2023    : SKB 3 Menteri (perubahan kedua) -> data/reference/cuti_bersama.csv
* Ramadan 1444 H       : data/reference/ramadan.csv
* Cuaca harian         : Open-Meteo Historical Weather API (JSON, tanpa API key)
                         koordinat tiap kota cabang, zona Asia/Makassar (WITA)
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime

import pandas as pd
import requests

from ..config import get_settings

log = logging.getLogger("marcapada.external")

WEATHER_DAILY_VARS = ["temperature_2m_max", "temperature_2m_min", "precipitation_sum",
                      "precipitation_hours", "weather_code"]


def build_holiday_payload(years: list[int]) -> bytes:
    import holidays

    s = get_settings()
    nat = []
    for y in years:
        for d, name in sorted(holidays.country_holidays("ID", years=y).items()):
            nat.append({"date": d.isoformat(), "name": name, "type": "libur_nasional"})
    ref = s.reference_dir
    cuti = pd.read_csv(ref / "cuti_bersama.csv").to_dict(orient="records")
    ramadan = pd.read_csv(ref / "ramadan.csv").to_dict(orient="records")
    payload = {"source": "python-holidays (ID) + SKB 3 Menteri cuti bersama + kalender Ramadan",
               "generated_at": datetime.now().isoformat(timespec="seconds"),
               "years": years, "national_holidays": nat, "cuti_bersama": cuti, "ramadan": ramadan}
    return json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")


def fetch_weather(city: str, lat: float, lon: float, start: date, end: date,
                  url: str | None = None) -> bytes:
    """Panggil API cuaca dengan retry + exponential backoff.

    Melempar RuntimeError bila tetap gagal setelah HTTP_MAX_RETRIES percobaan;
    pemanggil (ingest) memutuskan apakah run menjadi DEGRADED atau FAILED.
    """
    s = get_settings()
    params = {"latitude": lat, "longitude": lon, "start_date": start.isoformat(),
              "end_date": end.isoformat(), "daily": ",".join(WEATHER_DAILY_VARS),
              "timezone": s.timezone}
    last = None
    for attempt in range(1, s.http_max_retries + 1):
        try:
            r = requests.get(url or s.weather_api_url, params=params, timeout=s.http_timeout_s)
            if r.status_code == 200:
                body = r.json()
                if "daily" not in body or not body["daily"].get("time"):
                    raise ValueError("respons API tanpa blok 'daily' (data corrupt/kosong)")
                body["_meta"] = {"city": city, "requested_at": datetime.now().isoformat(timespec="seconds"),
                                 "source": "Open-Meteo Historical Weather API", "params": params}
                return json.dumps(body).encode("utf-8")
            last = f"HTTP {r.status_code}: {r.text[:200]}"
        except Exception as exc:  # timeout, DNS, JSON rusak
            last = f"{type(exc).__name__}: {exc}"
        wait = 2 ** (attempt - 1)
        log.warning("API cuaca %s gagal (percobaan %d/%d): %s; retry %ds", city, attempt,
                    s.http_max_retries, last, wait)
        time.sleep(wait)
    raise RuntimeError(f"API cuaca {city} gagal setelah {s.http_max_retries} percobaan: {last}")


def parse_weather(raw: bytes) -> pd.DataFrame:
    body = json.loads(raw)
    d = body["daily"]
    df = pd.DataFrame({
        "city": body["_meta"]["city"],
        "weather_date": pd.to_datetime(d["time"]).date,
        "temp_max_c": d.get("temperature_2m_max"),
        "temp_min_c": d.get("temperature_2m_min"),
        "precipitation_mm": d.get("precipitation_sum"),
        "rain_hours": d.get("precipitation_hours"),
        "weather_code": d.get("weather_code"),
    })
    df["weather_code"] = pd.to_numeric(df["weather_code"], errors="coerce").round().astype("Int64")
    return df
