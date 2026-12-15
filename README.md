# Platform Big Data dan Prakiraan Permintaan per Jam Coffee Shop Marcapada di Kalimantan Selatan

Proyek UAS Kecerdasan Bisnis — Bidang **Big Data**
Muhammad Ghazi Rakhmadi · NIM 2410817310009 · Teknologi Informasi, Universitas Lambung Mangkurat

Tiga cabang Coffee Shop Marcapada di Kalimantan Selatan (Banjarmasin, Banjarbaru, Kotabaru).
Alur: **Source → Ingestion → Data Lake → ETL → Orchestration (Airflow) → Data Warehouse → Machine Learning → Evaluation → Dashboard → Insight → Decision**.

> **Data.** Data primer berupa ekspor transaksi POS harian tiga cabang Coffee Shop Marcapada (1 Januari – 30 Juni 2023,
> nilai dalam Rupiah). Lihat `data/source/README_SOURCE.md`.
> Lihat `data/source/README_SOURCE.md`.

## Hasil utama (eksekusi nyata)

| Komponen | Hasil |
|---|---|
| Data | 149.116 baris, 543 berkas POS harian, 4 sumber (CSV, XLSX, JSON kalender, JSON API Open-Meteo) |
| Pipeline | DAG Airflow 21 task, 3 run SUCCESS (40–66 dtk), idempoten & incremental |
| Kualitas | 55/55 cek lulus, quality gate ≤5%, 8/8 uji injeksi kegagalan lulus |
| DWH | PostgreSQL galaxy schema 5 dimensi + 4 fakta; rekonsiliasi Rp6.988.123.300 identik sumber–DWH |
| DR | Restore dump 0,9 dtk; rebuild penuh dari arsip bronze 19,3 dtk; RPO ≤ 24 jam |
| ML | XGBoost target rasio-level: WAPE 24,3% (baseline 51,8%), R² 0,80, WAPE harian 7,7% |
| Skalabilitas | Linear sampai 596 ribu baris (uji sintetis berlabel), ±7.700 baris/dtk |

## Struktur

```
data/source/        dataset sumber + README_SOURCE.md (asal-usul, checksum)
data/sample/        sampel 1.000 baris
data/reference/     store_master.xlsx, cuti_bersama.csv, ramadan.csv
src/marcapada/      paket pipeline (config, db, ops, lake, ingest, transform, quality, load_dw, gold, backup, ml/)
dags/               DAG Airflow marcapada_daily_pipeline
sql/                DDL ops/stg/dw/ml/mart, RBAC, query validasi
dashboard/          Streamlit (role bi_reader)
scripts/            fault_injection, dr_drill, benchmark, validate_dw, make_figures, screenshots
tests/              unit test (pytest)
docs/diagrams/      25 diagram PlantUML (.puml) + png/, palet cokelat
reports/            evidence/ (log & JSON uji), metrics/ (CSV/JSON), figures/ (grafik & screenshot)
docker/, docker-compose.yml
```

## Menjalankan

### A. Docker Compose
```bash
cp .env.example .env        # ganti semua password; .env TIDAK di-commit
docker compose up -d --build
# Airflow  : http://localhost:8080 (admin/admin)  → aktifkan DAG marcapada_daily_pipeline
# MinIO    : http://localhost:9001
# Dashboard: http://localhost:8501
docker compose exec airflow-scheduler python -m marcapada.cli export-pos --start 2023-01-01 --end 2023-06-30
docker compose exec airflow-scheduler airflow dags test marcapada_daily_pipeline 2023-07-01T02:00:00+08:00 -c '{"force_ml": true}'
```

### B. Lokal (Python 3.12 + PostgreSQL 16)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install "apache-airflow==2.10.5" --constraint https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.12.txt
cp .env.example .env
export PYTHONPATH=src
python -m marcapada.cli init-db --reset
python -m marcapada.cli export-pos --start 2023-01-01 --end 2023-05-31
source scripts/airflow_env.sh && airflow db migrate
airflow dags test marcapada_daily_pipeline 2023-06-01T02:00:00+08:00
python -m marcapada.cli export-pos --start 2023-06-01 --end 2023-06-30
airflow dags test marcapada_daily_pipeline 2023-07-01T02:00:00+08:00 -c '{"force_ml": true}'
streamlit run dashboard/app.py
```
Tanpa Airflow: `python -m marcapada.cli run --logical-date 2023-06-30 --ml`.

### Pengujian & bukti
```bash
python -m pytest -q tests          # unit test
python scripts/validate_dw.py      # query validasi + uji hak akses
python scripts/fault_injection.py  # 8 skenario kegagalan (DB uji terpisah)
python scripts/dr_drill.py         # latihan disaster recovery
python scripts/benchmark.py        # skalabilitas & latensi query
python scripts/make_figures.py     # grafik laporan (f01–f13)
python scripts/make_figures_extra.py  # grafik tambahan (f14–f32)
```

## Penanganan kegagalan (ringkas)

| Kejadian | Respons |
|---|---|
| API cuaca gagal | retry 3× backoff 1-2-4 dtk → DEGRADED + alert, pipeline lanjut |
| DB terputus | retry koneksi eksponensial; Airflow retry 2× → FAILED + alert CRITICAL |
| Berkas corrupt | dikarantina (`quarantine/`), manifest QUARANTINED |
| Data invalid > 5% | quality gate menghentikan load DWH |
| Transform/load crash | transaksi ROLLBACK, re-run idempoten |
| Server hilang | restore pg_dump + `apply_grants()` atau rebuild dari arsip bronze |

## Diagram
Kode PlantUML ada di `docs/diagrams/`; peta letak tiap diagram di laporan: `docs/PETA_DIAGRAM.md`.
