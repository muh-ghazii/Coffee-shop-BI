# Pintasan perintah (Linux/macOS/WSL). Jalankan dari root repositori.
PY ?= python
export PYTHONPATH := src

init:            ## buat database, role, skema
	$(PY) -m marcapada.cli init-db --reset
export-jan-mei:  ## simulasi ekspor POS harian Jan-Mei
	$(PY) -m marcapada.cli export-pos --start 2023-01-01 --end 2023-05-31
export-juni:     ## simulasi ekspor POS harian Juni
	$(PY) -m marcapada.cli export-pos --start 2023-06-01 --end 2023-06-30
run:             ## jalankan pipeline tanpa Airflow (+ML)
	$(PY) -m marcapada.cli run --logical-date 2023-06-30 --ml
dashboard:
	streamlit run dashboard/app.py
test:
	$(PY) -m pytest -q tests
chaos:           ## uji injeksi kegagalan (DB uji terpisah)
	$(PY) scripts/fault_injection.py
dr:              ## latihan disaster recovery
	$(PY) scripts/dr_drill.py
bench:           ## uji skalabilitas
	$(PY) scripts/benchmark.py
validate:
	$(PY) scripts/validate_dw.py
figures:
	$(PY) scripts/make_figures.py
diagrams:        ## render PlantUML -> docs/diagrams/png (butuh Java + plantuml.jar)
	cd docs/diagrams && java -jar plantuml.jar -tpng -o png *.puml   (unduh plantuml.jar dari github.com/plantuml/plantuml/releases)
