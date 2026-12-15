"""Black box testing dashboard Streamlit (dashboard/app.py).

Dashboard diperlakukan sebagai kotak hitam: pengujian hanya memberi input lewat
widget yang dilihat pengguna (filter cabang, rentang tanggal, kategori) dan
memeriksa output yang tampil (KPI, judul, tab, tabel, grafik, pesan error).
Nilai yang diharapkan dihitung dari ORACLE independen: query langsung ke
dw.fact_sales + dimensi, bukan dari view mart yang dibaca dashboard.

Teknik: equivalence partitioning (EP) dan boundary value analysis (BVA).
Hasil: reports/evidence/blackbox_dashboard.json dan .md
Jalankan (di dalam kontainer dashboard, lihat README):
    python scripts/blackbox_dashboard.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("MARCAPADA_HOME", str(ROOT))

from streamlit.testing.v1 import AppTest  # noqa: E402

from marcapada.db import read_sql  # noqa: E402

APP = str(ROOT / "dashboard" / "app.py")
OUT = ROOT / "reports" / "evidence"
STORES = ["Marcapada Banjarbaru", "Marcapada Banjarmasin", "Marcapada Kotabaru"]
D_MIN, D_MAX = date(2023, 1, 1), date(2023, 6, 30)


# ------------------------------------------------------------------ oracle
def oracle_kpi(stores: list[str], d0: date, d1: date, cats: list[str] | None = None) -> dict:
    """KPI yang seharusnya tampil, dihitung langsung dari tabel fakta atomik."""
    if not stores:
        return {"rev": 0, "trx": 0, "qty": 0, "growth": 0.0}
    st_in = "','".join(stores)
    cat_in = "','".join(cats or [])
    cat_sql = f" AND p.product_category IN ('{cat_in}')" if cats else ""
    src = """FROM dw.fact_sales f JOIN dw.dim_store s USING (store_key) JOIN dw.dim_date d USING (date_key)
             JOIN dw.dim_product p USING (product_key)"""
    k = read_sql(f"""SELECT COALESCE(SUM(f.revenue_idr),0) rev, COUNT(*) trx, COALESCE(SUM(f.quantity),0) qty {src}
                     WHERE s.store_name IN ('{st_in}') AND d.full_date BETWEEN '{d0}' AND '{d1}'{cat_sql}""").iloc[0]
    m = read_sql(f"""SELECT d.year_num, d.month_num, SUM(f.revenue_idr) rev {src}
                     WHERE s.store_name IN ('{st_in}') AND d.full_date BETWEEN '{d0}' AND '{d1}'{cat_sql}
                     GROUP BY 1,2 ORDER BY 1,2""")
    growth = (float(m.rev.iloc[-1]) / float(m.rev.iloc[0]) - 1) * 100 if len(m) > 1 else 0.0
    return {"rev": float(k.rev), "trx": int(k.trx), "qty": int(k.qty), "growth": growth}


def fmt_rupiah(x: float) -> str:
    """Format Rupiah sesuai spesifikasi tampilan: M (miliar), jt (juta), titik ribuan."""
    def idn(s: str) -> str:
        return s.replace(",", "X").replace(".", ",").replace("X", ".")
    if abs(x) >= 1e9:
        return "Rp" + idn(f"{x/1e9:,.2f}") + " M"
    if abs(x) >= 1e6:
        return "Rp" + idn(f"{x/1e6:,.1f}") + " jt"
    return "Rp" + f"{x:,.0f}".replace(",", ".")


def fmt_num(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def expected_kpi_strings(o: dict) -> dict:
    return {
        "Total pendapatan": fmt_rupiah(o["rev"]),
        "Transaksi": fmt_num(o["trx"]),
        "Unit terjual": fmt_num(o["qty"]),
        "Rata-rata per transaksi": fmt_rupiah(o["rev"] / max(o["trx"], 1)),
        "Pertumbuhan bulan awal→akhir": f"{o['growth']:,.1f}%".replace(".", ","),
    }


# ------------------------------------------------------------------ helper UI
def fresh() -> AppTest:
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    return at


def kpis(at: AppTest) -> dict:
    return {m.label: m.value for m in at.metric}


def set_filters(at: AppTest, stores=None, dates=None, cats=None) -> AppTest:
    if stores is not None:
        at.sidebar.multiselect[0].set_value(stores)
    if dates is not None:
        at.sidebar.date_input[0].set_value(dates)
    if cats is not None:
        at.sidebar.multiselect[1].set_value(cats)
    return at.run()


def errors(at: AppTest) -> list[str]:
    return [e.value if hasattr(e, "value") else str(e) for e in at.exception]


def plot_specs(at: AppTest) -> list[dict]:
    specs = []
    for el in at.get("plotly_chart"):
        try:
            specs.append(json.loads(el.proto.spec))
        except Exception:  # noqa: BLE001
            try:
                specs.append(json.loads(el.proto.figure.spec))
            except Exception:  # noqa: BLE001
                specs.append({})
    return specs


def chart_by_title(at: AppTest, title: str) -> dict | None:
    for s in plot_specs(at):
        # Sejak tampilan responsif, judul grafik dirender sebagai heading HTML dan teksnya disimpan di layout.meta.
        meta = s.get("layout", {}).get("meta") or {}
        t = (s.get("layout", {}).get("title") or {})
        t = (meta.get("title") if isinstance(meta, dict) else None) or (t.get("text") if isinstance(t, dict) else t)
        if t and title in t:
            return s
    return None


def compare_kpi(at: AppTest, o: dict) -> tuple[bool, str]:
    got, exp = kpis(at), expected_kpi_strings(o)
    diff = {k: (got.get(k), v) for k, v in exp.items() if got.get(k) != v}
    shown = "; ".join(f"{k}={got.get(k)}" for k in exp)
    if diff:
        return False, shown + " | BEDA (tampil, harapan): " + json.dumps(diff, ensure_ascii=False)
    return True, shown + " (sama dengan oracle dw.fact_sales)"


# ------------------------------------------------------------------ test case
@dataclass
class Case:
    id: str
    fitur: str
    skenario: str
    teknik: str
    langkah: str
    input: str
    harapan: str
    run: Callable[[], tuple[bool, str]]
    hasil: str = ""
    status: str = ""
    durasi_s: float = 0.0
    catatan: str = field(default="")


def tc01():
    at = fresh()
    if errors(at):
        return False, f"Exception: {errors(at)}"
    title = at.title[0].value if at.title else "-"
    tabs = [t.label for t in at.tabs]
    ok_kpi, kpi_txt = compare_kpi(at, oracle_kpi(STORES, D_MIN, D_MAX))
    ok = title.startswith("Dashboard Penjualan") and tabs == ["Ringkasan", "Pola Jam & Hari", "Produk & Segmen",
                                                             "Prakiraan & Staf", "Simulasi Prakiraan",
                                                             "Kesehatan Data"] and ok_kpi
    return ok, f"Judul '{title}'; tab: {', '.join(tabs)}; {kpi_txt}"


def tc_store(stores):
    def _r():
        at = set_filters(fresh(), stores=stores)
        if errors(at):
            return False, f"Exception: {errors(at)}"
        ok, txt = compare_kpi(at, oracle_kpi(stores, D_MIN, D_MAX))
        pie = chart_by_title(at, "Kontribusi pendapatan cabang")
        labels = sorted(pie["data"][0].get("labels", [])) if pie and pie.get("data") else None
        if labels is not None:
            ok = ok and labels == sorted(stores)
            txt += f"; donat kontribusi berisi: {', '.join(labels)}"
        return ok, txt
    return _r


def _empty_filter(stores=None, cats=None, word="cabang"):
    at = set_filters(fresh(), stores=stores, cats=cats)
    errs = errors(at)
    if errs:
        return False, f"Dashboard menampilkan error: {errs[0][:160]}"
    warn = [w.value for w in at.warning]
    ok = any(f"minimal satu {word}" in w for w in warn)
    return ok, (f"Tidak error; muncul peringatan: \"{warn[0]}\"; KPI dan grafik tidak ditampilkan" if warn
                else "Tidak error; tidak ada pesan yang meminta pengguna memilih " + word)


def tc_empty_store():
    return _empty_filter(stores=[], word="cabang")


def tc_dates(d0, d1):
    def _r():
        at = set_filters(fresh(), dates=(d0, d1))
        if errors(at):
            return False, f"Exception: {errors(at)}"
        ok, txt = compare_kpi(at, oracle_kpi(STORES, d0, d1))
        cap = [c.value for c in at.caption if "Coffee Shop Marcapada ·" in c.value]
        return ok, txt + (f"; keterangan periode: '{cap[0]}'" if cap else "")
    return _r


def tc_partial_date():
    at = set_filters(fresh(), dates=(date(2023, 3, 1),))
    if errors(at):
        return False, f"Exception: {errors(at)}"
    k = kpis(at)
    full = expected_kpi_strings(oracle_kpi(STORES, D_MIN, D_MAX))["Total pendapatan"]
    info = [i.value for i in at.info]
    ok = any("belum lengkap" in i for i in info)
    return ok, (f"Tidak error; Total pendapatan={k.get('Total pendapatan')} (seluruh periode = {full}); "
                + (f"muncul info: \"{info[0]}\"" if info else "tidak ada info bahwa rentang belum lengkap"))


def tc_category(cats):
    def _r():
        at = set_filters(fresh(), cats=cats)
        if errors(at):
            return False, f"Exception: {errors(at)}"
        bar = chart_by_title(at, "Pendapatan per kategori")
        top = chart_by_title(at, "10 produk pendapatan tertinggi")
        bar_cats = sorted(set(bar["data"][0].get("y", []))) if bar and bar.get("data") else []
        top_cats = sorted({tr.get("name") for tr in (top or {}).get("data", []) if tr.get("name")})
        ok = bar_cats == sorted(cats) and set(top_cats) <= set(cats)
        return ok, f"Grafik kategori: {', '.join(bar_cats) or '-'}; kategori di 10 produk teratas: {', '.join(top_cats) or '-'}"
    return _r


def tc_category_kpi():
    at = set_filters(fresh(), cats=["Coffee"])
    if errors(at):
        return False, f"Exception: {errors(at)}"
    return compare_kpi(at, oracle_kpi(STORES, D_MIN, D_MAX, ["Coffee"]))


def tc_empty_category():
    return _empty_filter(cats=[], word="kategori")


def tc_insight_share_multi():
    import re
    at = fresh()
    txt = " ".join(m.value for m in at.markdown)
    shown = dict(re.findall(r"(Banjarmasin|Banjarbaru|Kotabaru) ([\d,]+)%", txt))
    o = read_sql("""SELECT s.store_name, SUM(f.revenue_idr) rev FROM dw.fact_sales f JOIN dw.dim_store s USING (store_key)
                    GROUP BY 1""")
    o["pct"] = o.rev.astype(float) / o.rev.astype(float).sum() * 100
    exp = {n.replace("Marcapada ", ""): f"{v:.1f}".replace(".", ",") for n, v in zip(o.store_name, o.pct)}
    return shown == exp, f"Insight menampilkan porsi {shown or '-'}; oracle dw.fact_sales {exp}"


def tc_model():
    at = fresh()
    k = kpis(at)
    reg = read_sql("SELECT model_name FROM ml.model_registry WHERE is_selected").model_name.tolist()
    met = read_sql("""SELECT m.metric_name, m.metric_value FROM ml.model_metric m JOIN ml.model_registry r USING (model_id)
                      WHERE r.is_selected AND m.split_name='test' AND m.metric_name IN ('WAPE','MAE','R2')""")
    v = dict(zip(met.metric_name, met.metric_value.astype(float)))
    exp_model = reg[0].replace("_", " ") if reg else "-"
    exp_wape = f"{v.get('WAPE', 0):.1f}%".replace(".", ",")
    ok = k.get("Model terpilih") == exp_model and k.get("WAPE hold-out (per jam)") == exp_wape
    return ok, (f"Model terpilih={k.get('Model terpilih')} (registri: {exp_model}); "
                f"WAPE={k.get('WAPE hold-out (per jam)')} (oracle {exp_wape}); MAE={k.get('MAE (unit/jam)')}; R²={k.get('R²')}")


def tc_staffing_one_store():
    at = set_filters(fresh(), stores=["Marcapada Kotabaru"])
    if errors(at):
        return False, f"Exception: {errors(at)}"
    tables = [d.value for d in at.dataframe]
    staff = [t for t in tables if list(t.columns) and set(map(str, t.columns)) <= {"Banjarmasin", "Banjarbaru", "Kotabaru"}]
    cols = list(map(str, staff[0].columns)) if staff else []
    return cols == ["Kotabaru"], f"Kolom tabel rekomendasi barista: {', '.join(cols) or '(tabel tidak ditemukan)'}"


def tc_health():
    at = fresh()
    k = kpis(at)
    n_run = int(read_sql("SELECT count(*) n FROM ops.pipeline_run").n[0])
    dq = read_sql("SELECT status, count(*) n FROM ops.dq_result GROUP BY 1")
    pct = dq[dq.status == "PASS"].n.sum() / max(dq.n.sum(), 1) * 100
    exp_pct = f"{pct:.1f}%".replace(".", ",")
    ok = k.get("Run pipeline tercatat") == fmt_num(n_run) and k.get("Cek kualitas LULUS") == exp_pct
    return ok, (f"Run tercatat={k.get('Run pipeline tercatat')} (oracle {n_run}); "
                f"Cek kualitas LULUS={k.get('Cek kualitas LULUS')} (oracle {exp_pct})")


def tc_insight_one_store():
    at = set_filters(fresh(), stores=["Marcapada Banjarmasin"])
    txt = " ".join(m.value for m in at.markdown)
    still = "±33%" in txt or "Cabang seimbang" in txt
    single = "hanya satu cabang dipilih" in txt
    if still:
        return False, "Insight 'Cabang seimbang ±33%' MASIH tampil walau hanya 1 cabang dipilih"
    return single, ("Insight berganti menjadi 'Perbandingan cabang: hanya satu cabang dipilih …'" if single
                    else "Insight porsi cabang tidak tampil sama sekali")


def tc_insight_trx_growth(stores: list[str] | None = None):
    def _r():
        import re
        at = set_filters(fresh(), stores=stores) if stores else fresh()
        txt = " ".join(m.value for m in at.markdown)
        hit = re.search(r"transaksi naik (-?[\d.,]+)%", txt)
        shown = hit.group(1) if hit else None
        st_in = "','".join(stores or STORES)
        m = read_sql(f"""SELECT d.month_num, COUNT(*) trx FROM dw.fact_sales f JOIN dw.dim_date d USING (date_key)
                         JOIN dw.dim_store s USING (store_key) WHERE s.store_name IN ('{st_in}') GROUP BY 1 ORDER BY 1""")
        exp = (m.trx.iloc[-1] / m.trx.iloc[0] - 1) * 100
        exp_txt = f"{exp:,.0f}".replace(",", ".")
        return shown == exp_txt, (f"Insight menulis 'transaksi naik {shown}%'; pertumbuhan jumlah transaksi Jan→Jun "
                                  f"menurut dw.fact_sales = {exp:.2f}% (dibulatkan {exp_txt}%)")
    return _r


def _n_points(arr) -> int:
    """Jumlah titik pada array Plotly; Plotly 6+ menyimpan array numerik sebagai {dtype, bdata} base64."""
    if arr is None:
        return 0
    if isinstance(arr, dict) and "bdata" in arr:
        import base64

        import numpy as np
        return int(np.frombuffer(base64.b64decode(arr["bdata"]), dtype=np.dtype(arr["dtype"])).size)
    return len(arr)


def tc_kmeans():
    at = fresh()
    sc = chart_by_title(at, "Segmentasi produk (K-Means)")
    segs = sorted({tr.get("name") for tr in (sc or {}).get("data", []) if tr.get("name")})
    n_pts = sum(_n_points(tr.get("x")) for tr in (sc or {}).get("data", []))
    db = read_sql("SELECT cluster_label, count(*) n FROM ml.product_cluster GROUP BY 1")
    tbl = [d.value for d in at.dataframe if "Segmen" in d.value.columns]
    ok = bool(sc) and segs == sorted(db.cluster_label) and n_pts == int(db.n.sum()) and bool(tbl) and len(tbl[0]) == len(db)
    return ok, (f"Grafik K-Means tampil dengan {len(segs)} segmen dan {n_pts} produk (oracle ml.product_cluster: "
                f"{len(db)} segmen, {int(db.n.sum())} produk); tabel ringkasan segmen {len(tbl[0]) if tbl else 0} baris")


def tc_combo():
    d = date(2023, 6, 30)
    at = set_filters(fresh(), stores=["Marcapada Banjarbaru"], dates=(d, d), cats=["Bakery"])
    if errors(at):
        return False, f"Exception: {errors(at)}"
    return compare_kpi(at, oracle_kpi(["Marcapada Banjarbaru"], d, d, ["Bakery"]))


# ------------------------------------------------------------------ simulasi prakiraan (input -> model ML)
H0, H1 = date(2023, 7, 1), date(2023, 7, 7)


def run_sim(store="Marcapada Banjarbaru", d=H0, hours=(6, 20), cap=25, chg=0) -> AppTest:
    """Isi form Simulasi Prakiraan seperti pengguna, lalu tekan 'Hitung prakiraan'."""
    at = fresh()
    at.selectbox(key="sim_store").set_value(store)
    at.date_input(key="sim_date").set_value(d)
    at.slider(key="sim_hours").set_value(hours)
    at.number_input(key="sim_cap").set_value(cap)
    at.slider(key="sim_chg").set_value(chg)
    return at.button(key="sim_submit").click().run()


def sim_table(at: AppTest):
    for df in (d.value for d in at.dataframe):
        if {"Jam", "Prakiraan (unit)", "Barista"} <= set(map(str, df.columns)):
            return df
    return None


def oracle_plan(store: str, d: date):
    """Rencana yang ditulis pipeline ML (forecast.train_forecast) ke ml.staffing_plan."""
    return read_sql(f"""SELECT p.hour_key, p.predicted_qty::float q, p.recommended_barista b FROM ml.staffing_plan p
                        JOIN dw.dim_store s USING (store_key) WHERE s.store_name='{store}' AND p.plan_date='{d}'
                        ORDER BY 1""")


def tc_sim_match(store: str, d: date):
    def run():
        at = run_sim(store, d)
        if errors(at):
            return False, f"Exception: {errors(at)}"
        t, o = sim_table(at), oracle_plan(store, d)
        if t is None:
            return False, "Tabel hasil simulasi tidak tampil"
        got_q = [round(float(x), 1) for x in t["Prakiraan (unit)"]]
        exp_q = [round(float(x), 1) for x in o.q]
        ok = got_q == exp_q and list(map(int, t.Barista)) == list(map(int, o.b))
        k = kpis(at)
        return ok, (f"{len(t)} jam; total tampil {k.get('Prakiraan unit terjual')} (oracle {fmt_num(sum(o.q))}); "
                    f"barista maks {k.get('Barista maksimum')}; "
                    + ("semua jam sama dengan ml.staffing_plan" if ok else f"BEDA: tampil {got_q} vs oracle {exp_q}"))
    return run


def tc_sim_scenario():
    a0, a1 = run_sim(chg=0), run_sim(chg=30)
    if errors(a1):
        return False, f"Exception: {errors(a1)}"
    t0, t1 = sim_table(a0), sim_table(a1)
    s0, s1 = float(t0["Prakiraan (unit)"].sum()), float(t1["Prakiraan (unit)"].sum())
    delta = kpis(a1).get("Prakiraan unit terjual")
    ok = s1 > s0 and int(t1.Barista.sum()) >= int(t0.Barista.sum())
    return ok, f"Total 0% = {s0:.0f} unit, +30% = {s1:.0f} unit ({(s1 / s0 - 1) * 100:+.1f}%); KPI tampil {delta}"


def tc_sim_capacity(cap: int):
    def run():
        at = run_sim(cap=cap)
        if errors(at):
            return False, f"Exception: {errors(at)}"
        t = sim_table(at)
        exp = [max(1, -(-float(q) // cap)) for q in t["Prakiraan (unit)"]]
        # tabel dibulatkan 1 desimal, jadi cocokkan rumus dengan toleransi pembulatan
        ok = all(abs(int(b) - e) <= 1 for b, e in zip(t.Barista, exp)) and min(map(int, t.Barista)) >= 1
        return ok, f"Kapasitas {cap}: barista per jam {list(map(int, t.Barista))}; minimal 1 di setiap jam"
    return run


def tc_sim_hours():
    at = run_sim(hours=(12, 12))
    if errors(at):
        return False, f"Exception: {errors(at)}"
    t = sim_table(at)
    jam = list(t.Jam) if t is not None else []
    return jam == ["12:00"], f"Jam pada tabel: {', '.join(jam) or '(kosong)'}"


def tc_sim_date_bounds():
    at = fresh()
    w = at.date_input(key="sim_date")
    lo, hi = w.proto.min, w.proto.max
    return (lo == H0.isoformat() and hi == H1.isoformat(),
            f"Batas kalender: {lo} s.d. {hi} (harapan {H0} s.d. {H1}); 30-06-2023 dan 08-07-2023 tidak dapat dipilih")


def tc_sim_initial():
    at = fresh()
    msg = " ".join(i.value for i in at.info)
    ok = sim_table(at) is None and "Hitung prakiraan" in msg
    return ok, f"Sebelum tombol ditekan: tabel hasil {'tidak ' if sim_table(at) is None else ''}tampil; pesan: '{msg[:70]}'"


CASES = [
    Case("BB-01", "Halaman utama", "Membuka dashboard dengan filter bawaan", "EP (kelas valid)",
         "Buka http://localhost:8501", "Filter bawaan: 3 cabang, 01-01-2023 s.d. 30-06-2023, 9 kategori",
         "Tampil judul, 6 tab, 5 KPI; nilai KPI sama dengan data DWH", tc01),
    Case("BB-02", "Filter cabang", "Memilih satu cabang", "EP (1 anggota)",
         "Hapus cabang lain di filter Cabang", "Cabang = Banjarmasin",
         "KPI dan donat kontribusi hanya untuk Banjarmasin", tc_store(["Marcapada Banjarmasin"])),
    Case("BB-03", "Filter cabang", "Memilih dua cabang", "EP (sebagian anggota)",
         "Hapus satu cabang", "Cabang = Banjarbaru, Kotabaru",
         "KPI = gabungan dua cabang terpilih", tc_store(["Marcapada Banjarbaru", "Marcapada Kotabaru"])),
    Case("BB-04", "Filter cabang", "Mengosongkan seluruh cabang", "BVA (0 anggota)",
         "Klik ikon hapus semua pada filter Cabang", "Cabang = (kosong)",
         "Dashboard tidak error dan menampilkan pesan untuk memilih minimal satu cabang", tc_empty_store),
    Case("BB-05", "Filter tanggal", "Rentang satu hari pada batas bawah", "BVA (min, min)",
         "Pilih tanggal awal dan akhir = 01-01-2023", "01-01-2023 s.d. 01-01-2023",
         "KPI = penjualan 1 Januari 2023", tc_dates(D_MIN, D_MIN)),
    Case("BB-06", "Filter tanggal", "Rentang satu hari pada batas atas", "BVA (maks, maks)",
         "Pilih tanggal awal dan akhir = 30-06-2023", "30-06-2023 s.d. 30-06-2023",
         "KPI = penjualan 30 Juni 2023", tc_dates(D_MAX, D_MAX)),
    Case("BB-07", "Filter tanggal", "Rentang satu bulan di tengah periode", "EP (kelas valid)",
         "Pilih 01-03-2023 s.d. 31-03-2023", "01-03-2023 s.d. 31-03-2023",
         "KPI = penjualan Maret 2023", tc_dates(date(2023, 3, 1), date(2023, 3, 31))),
    Case("BB-08", "Filter tanggal", "Baru memilih tanggal awal (rentang belum lengkap)", "EP (kelas tidak lengkap)",
         "Klik tanggal awal saja, belum memilih tanggal akhir", "01-03-2023 s.d. (belum dipilih)",
         "Dashboard tidak error dan memberi tahu bahwa rentang belum lengkap", tc_partial_date),
    Case("BB-09", "Filter kategori", "Memilih satu kategori", "EP (1 anggota)",
         "Sisakan Coffee di filter Kategori", "Kategori = Coffee",
         "Grafik pendapatan per kategori dan 10 produk teratas hanya berisi Coffee", tc_category(["Coffee"])),
    Case("BB-10", "Filter kategori", "Memilih dua kategori", "EP (sebagian anggota)",
         "Sisakan Tea dan Bakery", "Kategori = Tea, Bakery",
         "Grafik hanya berisi Tea dan Bakery", tc_category(["Tea", "Bakery"])),
    Case("BB-11", "Filter kategori", "Mengosongkan seluruh kategori", "BVA (0 anggota)",
         "Klik ikon hapus semua pada filter Kategori", "Kategori = (kosong)",
         "Dashboard tidak error dan menampilkan pesan untuk memilih minimal satu kategori", tc_empty_category),
    Case("BB-12", "Filter kategori", "KPI ringkasan mengikuti filter kategori", "EP (konsistensi filter)",
         "Sisakan Coffee lalu lihat KPI Total pendapatan", "Kategori = Coffee",
         "Lima KPI sama dengan penjualan kategori Coffee di dw.fact_sales", tc_category_kpi),
    Case("BB-13", "Tab Prakiraan & Staf", "Menampilkan model terpilih dan metriknya", "EP (kelas valid)",
         "Buka tab Prakiraan & Staf", "Filter bawaan",
         "Nama model dan WAPE sama dengan registri model (ml.model_registry)", tc_model),
    Case("BB-14", "Tab Prakiraan & Staf", "Rekomendasi barista untuk satu cabang", "EP (1 anggota)",
         "Pilih cabang Kotabaru lalu buka tab Prakiraan & Staf", "Cabang = Kotabaru",
         "Tabel rekomendasi barista hanya berisi kolom Kotabaru", tc_staffing_one_store),
    Case("BB-15", "Tab Kesehatan Data", "Menampilkan jumlah run dan persentase cek kualitas", "EP (kelas valid)",
         "Buka tab Kesehatan Data", "Filter bawaan",
         "Jumlah run dan % cek LULUS sama dengan tabel ops", tc_health),
    Case("BB-16", "Insight & rekomendasi", "Teks insight mengikuti cabang terpilih", "EP (1 anggota)",
         "Pilih hanya Banjarmasin lalu baca kotak insight", "Cabang = Banjarmasin",
         "Insight tidak menyatakan porsi tiap cabang ±33%, tetapi menyebut hanya satu cabang dipilih",
         tc_insight_one_store),
    Case("BB-17", "Kombinasi filter", "Tiga filter sekaligus pada batas atas", "BVA + kombinasi",
         "Pilih Banjarbaru, 30-06-2023 s.d. 30-06-2023, kategori Bakery", "Banjarbaru; 30-06-2023; Bakery",
         "Tidak error; KPI = penjualan Bakery di Banjarbaru 30 Juni 2023", tc_combo),
    Case("BB-19", "Insight & rekomendasi", "Angka pertumbuhan transaksi pada teks insight", "EP (kebenaran output)",
         "Baca kotak 'Pertumbuhan dari volume' dengan filter bawaan", "Filter bawaan",
         "Persentase 'transaksi naik' sama dengan pertumbuhan jumlah transaksi Januari→Juni", tc_insight_trx_growth()),
    Case("BB-21", "Insight & rekomendasi", "Angka pertumbuhan transaksi untuk satu cabang", "EP (1 anggota)",
         "Pilih hanya Banjarmasin lalu baca kotak 'Pertumbuhan dari volume'", "Cabang = Banjarmasin",
         "Persentase 'transaksi naik' sama dengan pertumbuhan transaksi Banjarmasin Januari→Juni",
         tc_insight_trx_growth(["Marcapada Banjarmasin"])),
    Case("BB-22", "Insight & rekomendasi", "Porsi pendapatan tiap cabang pada insight", "EP (kebenaran output)",
         "Baca kotak insight perbandingan cabang dengan filter bawaan", "Filter bawaan",
         "Porsi tiap cabang sama dengan perhitungan dari dw.fact_sales", tc_insight_share_multi),
    Case("BB-20", "Tab Produk & Segmen", "Menampilkan hasil segmentasi produk K-Means", "EP (kelas valid)",
         "Buka tab Produk & Segmen", "Filter bawaan",
         "Grafik dan tabel segmen sesuai hasil clustering (ml.product_cluster)", tc_kmeans),
    Case("BB-23", "Simulasi Prakiraan (input ML)", "Membuka tab sebelum mengisi input", "EP (kelas belum diisi)",
         "Buka tab Simulasi Prakiraan tanpa menekan tombol", "(belum ada input)",
         "Belum ada hasil; tampil petunjuk untuk menekan Hitung prakiraan", tc_sim_initial),
    Case("BB-24", "Simulasi Prakiraan (input ML)", "Prakiraan model pada tanggal batas bawah horizon", "BVA (min)",
         "Pilih Banjarbaru, 01-07-2023, jam 06–20, kapasitas 25, perubahan 0%, tekan Hitung prakiraan",
         "Banjarbaru; 01-07-2023; 0%; kapasitas 25",
         "Prakiraan dan barista per jam sama dengan hasil pipeline ML (ml.staffing_plan)",
         tc_sim_match("Marcapada Banjarbaru", H0)),
    Case("BB-25", "Simulasi Prakiraan (input ML)", "Prakiraan model pada tanggal batas atas horizon", "BVA (maks)",
         "Pilih Kotabaru, 07-07-2023, jam 06–20, kapasitas 25, perubahan 0%, tekan Hitung prakiraan",
         "Kotabaru; 07-07-2023; 0%; kapasitas 25",
         "Prakiraan dan barista per jam sama dengan hasil pipeline ML (ml.staffing_plan)",
         tc_sim_match("Marcapada Kotabaru", H1)),
    Case("BB-26", "Simulasi Prakiraan (input ML)", "Tanggal di luar horizon prakiraan", "BVA (min-1, maks+1)",
         "Buka kalender Tanggal prakiraan", "30-06-2023 dan 08-07-2023",
         "Kalender hanya menerima 01-07-2023 s.d. 07-07-2023", tc_sim_date_bounds),
    Case("BB-27", "Simulasi Prakiraan (input ML)", "Skenario kenaikan permintaan +30%", "EP (skenario naik)",
         "Ubah Perubahan permintaan menjadi +30% lalu tekan Hitung prakiraan", "Banjarbaru; 01-07-2023; +30%",
         "Total prakiraan model naik dibanding skenario 0% dan kebutuhan barista tidak turun", tc_sim_scenario),
    Case("BB-28", "Simulasi Prakiraan (input ML)", "Kapasitas barista minimum", "BVA (min)",
         "Isi Kapasitas 1 barista = 5 lalu tekan Hitung prakiraan", "Kapasitas = 5",
         "Barista = pembulatan ke atas prakiraan ÷ 5, minimal 1 orang per jam", tc_sim_capacity(5)),
    Case("BB-29", "Simulasi Prakiraan (input ML)", "Kapasitas barista maksimum", "BVA (maks)",
         "Isi Kapasitas 1 barista = 100 lalu tekan Hitung prakiraan", "Kapasitas = 100",
         "Setiap jam cukup 1 barista (prakiraan per jam < 100 unit)", tc_sim_capacity(100)),
    Case("BB-30", "Simulasi Prakiraan (input ML)", "Rentang jam satu jam saja", "BVA (rentang 1)",
         "Geser Jam operasional menjadi 12:00–12:00 lalu tekan Hitung prakiraan", "Jam 12–12",
         "Tabel hanya berisi jam 12:00", tc_sim_hours),
]

# Kasus yang hanya bisa diuji lewat antarmuka browser (AppTest tidak mensimulasikan
# validasi ketik di komponen kalender). Dieksekusi manual pada 2026-12-10 di
# http://localhost:8501; bukti tangkapan layar ada di reports/figures/blackbox/.
MANUAL = [
    {"id": "BB-18", "fitur": "Filter tanggal", "skenario": "Mengetik tanggal di luar rentang data",
     "teknik": "BVA (min - 1 bulan)", "langkah": "Ketik 2022/12/01 – 2023/06/30 di kolom Rentang tanggal lalu Enter",
     "input": "01-12-2022 s.d. 30-06-2023",
     "harapan": "Input ditolak; rentang tetap dalam 01-01-2023 s.d. 30-06-2023; tidak error",
     "hasil": "Input ditolak; kolom tetap 2023/01/01 – 2023/06/30; kalender tidak dapat mundur sebelum Januari 2023; "
              "KPI tetap Rp6,99 M (bukti: bb18_tanggal_luar_rentang.jpg)",
     "status": "Berhasil", "durasi_s": 0, "catatan": "uji manual di browser"},
]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    for c in CASES:
        t0 = time.perf_counter()
        try:
            ok, actual = c.run()
        except Exception as exc:  # noqa: BLE001
            ok, actual = False, f"Pengujian gagal dieksekusi: {type(exc).__name__}: {exc}"
            c.catatan = traceback.format_exc(limit=3)
        c.durasi_s = round(time.perf_counter() - t0, 2)
        c.hasil, c.status = actual, ("Berhasil" if ok else "Gagal")
        print(f"[{c.status:8}] {c.id} {c.skenario} :: {actual}", flush=True)
        results.append({k: v for k, v in c.__dict__.items() if k != "run"})
    results += MANUAL
    results.sort(key=lambda r: r["id"])

    n_ok = sum(r["status"] == "Berhasil" for r in results)
    meta = {"dijalankan": datetime.now().isoformat(timespec="seconds"), "alat": "streamlit.testing.v1.AppTest",
            "aplikasi": "dashboard/app.py", "oracle": "dw.fact_sales + dimensi, ml.* (termasuk ml.staffing_plan untuk simulasi), ops.*",
            "total": len(results), "berhasil": n_ok, "gagal": len(results) - n_ok}
    (OUT / "blackbox_dashboard.json").write_text(json.dumps({"meta": meta, "kasus": results}, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")
    md = ["# Hasil Black Box Testing Dashboard", "",
          f"Dijalankan {meta['dijalankan']} dengan {meta['alat']}. Berhasil {n_ok} dari {len(results)} kasus.", "",
          "| ID | Fitur | Skenario | Teknik | Input | Hasil yang diharapkan | Hasil aktual | Status |",
          "|---|---|---|---|---|---|---|---|"]
    for r in results:
        cells = [r[k].replace("|", "/").replace("\n", " ") for k in
                 ("id", "fitur", "skenario", "teknik", "input", "harapan", "hasil", "status")]
        md.append("| " + " | ".join(cells) + " |")
    (OUT / "blackbox_dashboard.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"\nSelesai: {n_ok}/{len(results)} berhasil -> reports/evidence/blackbox_dashboard.json/.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
