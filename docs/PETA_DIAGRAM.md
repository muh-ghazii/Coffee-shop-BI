# Peta Diagram PlantUML

Kode sumber: `docs/diagrams/*.puml` (gaya bersama `_style.iuml`). Hasil render: `docs/diagrams/png/`.
Render ulang: `java -jar plantuml.jar -tpng -o png *.puml` (butuh Java + Graphviz) atau tempel kode ke https://www.plantuml.com/plantuml.

| Kode | Diagram | Berkas | Letak di laporan / PPT |
|---|---|---|---|
| D01 | Arsitektur Big Data end-to-end | D01_arsitektur_end_to_end.puml | 2.4 (versi ringkas di slide 4) |
| D02 | Use case diagram | D02_use_case.puml | 2.2 |
| D03 | DFD level 0 (konteks) | D03_dfd_level0.puml | 2.3.1 |
| D04 | DFD level 1 | D04_dfd_level1.puml | 2.4 |
| D05 | Struktur Data Lake medallion & partisi | D05_medallion_storage.puml | 2.5.2 |
| D06 | Activity diagram ETL | D06_activity_etl.puml | 2.6.1 |
| D07 | Flow extract/ingestion | D07_flow_extract.puml | 2.5.1 |
| D08 | Data flow transform & quality gate | D08_flow_transform_quality.puml | 2.6.3 |
| D09 | Flow load atomik & idempoten | D09_flow_load.puml | 2.6.4 |
| D10 | Struktur DAG Airflow | D10_dag_struktur.puml | 2.7 (slide 5 memakai screenshot Airflow) |
| D11 | Sequence run harian | D11_sequence_run_harian.puml | 2.7 |
| D12 | State diagram status run | D12_state_status_run.puml | 2.8.3 |
| D13 | Sequence penanganan kegagalan | D13_sequence_error_handling.puml | 2.8.2 |
| D14 | ERD galaxy schema | D14_erd_galaxy_schema.puml | 2.9.1; Lampiran 7; slide 6 |
| D15 | Class/module diagram | D15_class_diagram.puml | 2.9.4 |
| D16 | Object diagram satu transaksi | D16_object_diagram.puml | 2.9.4 |
| D17 | Keamanan RBAC | D17_keamanan_rbac.puml | 2.10.3 |
| D18 | Data lineage | D18_lineage.puml | 2.10.2 |
| D19 | Activity backup & DR | D19_activity_backup_dr.puml | 2.11 |
| D20 | Activity pipeline ML | D20_activity_ml.puml | 2.12.3 |
| D21 | Deployment Docker Compose | D21_deployment_docker.puml | 3.1.3 |
| D22 | Wireframe dashboard | D22_wireframe_dashboard.puml | 2.14 |
| D23 | Jadwal harian pipeline (WITA) | D23_jadwal_harian.puml | 2.7 |
| D24 | ETL ringkas tiga tahap | D24_etl_ringkas.puml | 2.6.1 |
| D25 | ETL detail: objek, tabel, kode aturan | D25_etl_detail.puml | 2.6.1 |

Palet warna: cokelat espresso–karamel–latte (`_style.iuml`), selaras dengan grafik `reports/figures/` dan tema dashboard `.streamlit/config.toml`.
