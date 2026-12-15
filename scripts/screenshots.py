"""Tangkap layar dashboard Streamlit (semua tab) & UI Airflow sebagai bukti implementasi.

Prasyarat: streamlit run dashboard/app.py (port 8501); airflow webserver (port 8080, opsional).
Pakai: python scripts/screenshots.py [--airflow | --simulasi] [--edge]
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/figures"
TABS = ["Ringkasan", "Pola Jam & Hari", "Produk & Segmen", "Prakiraan & Staf", "Kesehatan Data"]


def _launch(p):
    # Di Windows bisa memakai Edge bawaan (--edge) tanpa mengunduh Chromium Playwright.
    return p.chromium.launch(channel="msedge") if "--edge" in sys.argv else p.chromium.launch()


def _fit(pg) -> None:
    """Streamlit menggulir di dalam container, bukan <body>; tinggikan viewport agar seluruh isi tab tertangkap."""
    h = pg.evaluate("""() => { const m = document.querySelector('[data-testid=stMain]') || document.body;
        const c = m.querySelector('.block-container') || m; return Math.ceil(c.getBoundingClientRect().height) + 80; }""")
    pg.set_viewport_size({"width": 1500, "height": max(900, h)})
    pg.wait_for_timeout(2500)


def dashboard(p):
    b = _launch(p)
    pg = b.new_page(viewport={"width": 1500, "height": 2000}, device_scale_factor=2)
    pg.goto("http://localhost:8501", wait_until="networkidle")
    pg.wait_for_selector("text=Dashboard Penjualan", timeout=90000)
    pg.wait_for_timeout(6000)
    for i, t in enumerate(TABS):
        pg.get_by_role("tab", name=t).click()
        pg.wait_for_timeout(5000)
        _fit(pg)
        pg.screenshot(path=str(OUT / f"dash_{i+1}_{t.split()[0].lower()}.png"), full_page=True)
    # interaktivitas: filter satu cabang
    pg.get_by_role("tab", name="Ringkasan").click()
    pg.wait_for_timeout(1500)
    for name in ("Banjarbaru", "Kotabaru"):
        # label tag kini tanpa awalan "Marcapada " (format_func); dukung keduanya
        btn = pg.locator(f'button[aria-label="Remove {name}"], button[aria-label="Remove Marcapada {name}"]')
        btn.first.click()
        pg.wait_for_timeout(2500)
    pg.wait_for_timeout(4000)
    _fit(pg)
    pg.screenshot(path=str(OUT / "dash_6_filter_banjarmasin.png"), full_page=True)
    pg.get_by_role("tab", name="Prakiraan & Staf").click()
    pg.wait_for_timeout(5000)
    _fit(pg)
    pg.screenshot(path=str(OUT / "dash_7_prakiraan_banjarmasin.png"), full_page=True)
    b.close()


def simulasi(p):
    """Tab Simulasi Prakiraan: isi form bawaan (Banjarbaru, 1 Juli 2023, 0%, kapasitas 25) lalu hitung."""
    b = _launch(p)
    pg = b.new_page(viewport={"width": 1500, "height": 2000}, device_scale_factor=2)
    pg.goto("http://localhost:8501", wait_until="networkidle")
    pg.wait_for_selector("text=Dashboard Penjualan", timeout=90000)
    pg.wait_for_timeout(6000)
    pg.get_by_role("tab", name="Simulasi Prakiraan").click()
    pg.wait_for_timeout(4000)
    pg.get_by_role("button", name="Hitung prakiraan").click()
    pg.wait_for_selector("text=Kebutuhan barista per jam", timeout=60000)
    pg.wait_for_timeout(5000)
    _fit(pg)
    pg.screenshot(path=str(OUT / "dash_8_simulasi.png"), full_page=True)
    b.close()


def airflow(p):
    b = _launch(p)
    pg = b.new_page(viewport={"width": 1600, "height": 950}, device_scale_factor=2)
    pg.goto("http://localhost:8080/login/")
    pg.fill("#username", "admin"); pg.fill("#password", "admin")
    pg.click("input[type=submit], button[type=submit]")
    pg.wait_for_timeout(3000)
    base = "http://localhost:8080/dags/marcapada_daily_pipeline"
    for name, url in (("airflow_grid", f"{base}/grid"), ("airflow_graph", f"{base}/grid?tab=graph"),
                      ("airflow_dags", "http://localhost:8080/home")):
        pg.goto(url); pg.wait_for_timeout(7000)
        pg.screenshot(path=str(OUT / f"{name}.png"))
    b.close()


if __name__ == "__main__":
    with sync_playwright() as p:
        if "--airflow" in sys.argv:
            airflow(p)
        elif "--simulasi" in sys.argv:
            simulasi(p)
        else:
            dashboard(p)
            simulasi(p)
