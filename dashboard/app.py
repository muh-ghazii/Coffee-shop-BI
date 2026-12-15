"""Dashboard BI Coffee Shop Marcapada (Streamlit).

Sumber data: skema mart, ml, dan ops pada PostgreSQL (hasil pipeline) dengan role
baca-saja bi_reader. Dashboard TIDAK membaca berkas CSV mentah.
Jalankan:  streamlit run dashboard/app.py
"""
from __future__ import annotations

import base64
import html
import os
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("MARCAPADA_HOME", str(ROOT))
os.environ.setdefault("MARCAPADA_ENV_FILE", str(ROOT / ".env"))
from marcapada.db import read_sql  # noqa: E402

st.set_page_config(page_title="Dashboard Marcapada", page_icon=str(ROOT / "dashboard" / "assets" / "logo_marcapada.svg"), layout="wide")

# ------------------------------------------------------------------ design tokens
# Palet diambil dari bahan kopi: espresso, roast, caramel, crema, daun, dan buah kopi (cherry).
C = {
    "espresso": "#2B1B12", "roast": "#5C3A24", "caramel": "#C68A4E", "crema": "#EFE3D3",
    "foam": "#F7F3EF", "leaf": "#6E8B4E", "cherry": "#B4462F", "muted": "#8A776A", "line": "#EDE4DA",
}
PALETTE = {"Marcapada Banjarmasin": C["roast"], "Marcapada Banjarbaru": C["caramel"], "Marcapada Kotabaru": C["leaf"]}
KOPI = [C["roast"], C["caramel"], C["leaf"], C["cherry"], "#D9B98F", "#8A6A55", "#A9B98C", "#E7C9A0", "#4A3426"]
SEGMEN = [C["roast"], C["caramel"], C["leaf"], C["cherry"], "#D9B98F", "#8A6A55"]
FONT = "Poppins, -apple-system, Segoe UI, sans-serif"
px.defaults.color_discrete_sequence = KOPI

st.markdown(f"""<style>
@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700;800&display=swap');

/* Latar "crema swirl": satu-satunya elemen dekoratif, blur caramel & sage di pojok atas */
[data-testid="stAppViewContainer"] {{
  background:
    radial-gradient(38rem 26rem at 78% -6%, rgba(198,138,78,.30), transparent 70%),
    radial-gradient(30rem 22rem at 98% 18%, rgba(110,139,78,.16), transparent 70%),
    radial-gradient(34rem 24rem at 30% -12%, rgba(239,227,211,.9), transparent 70%),
    {C["foam"]};
}}
[data-testid="stHeader"] {{ background: transparent; }}
.block-container {{ padding-top: 1.6rem; padding-bottom: 2.5rem; max-width: 1360px; }}

/* Kartu kaca: metric ber-border dan container dengan key card_* */
[data-testid="stMetric"], [class*="st-key-card"] {{
  background: rgba(255,255,255,.72);
  backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px);
  border: 1px solid rgba(232,222,211,.9) !important;
  border-radius: 20px !important;
  box-shadow: 0 1px 2px rgba(43,27,18,.04), 0 8px 24px -12px rgba(92,58,36,.18);
}}
[class*="st-key-card"] {{ padding: 1.05rem 1.15rem 1.1rem; }}
[data-testid="stMetric"] {{ padding: .95rem 1.05rem .75rem; }}
[data-testid="stMetricLabel"] p {{ font-size: .82rem; font-weight: 600; color: {C["muted"]}; }}
[data-testid="stMetricValue"] {{ font-size: 1.5rem; font-weight: 700; letter-spacing: -.02em; color: {C["espresso"]}; }}
[data-testid="stMetricValue"] .stMarkdownEllipsis, [data-testid="stMetricValue"] p,
[data-testid="stMetricLabel"] .stMarkdownEllipsis, [data-testid="stMetricLabel"] p {{
  white-space: normal !important; overflow: visible !important; text-overflow: clip !important; line-height: 1.2;
}}
[data-testid="stMetricDelta"] {{ font-size: .76rem; font-weight: 600; }}

/* Tab sebagai segmented control berbentuk pill (Streamlit 1.67: role=tablist / data-testid=stTab) */
[data-testid="stTabs"] [role="tablist"] {{
  gap: .25rem; background: rgba(255,255,255,.7); padding: .3rem; border-radius: 999px;
  border: 1px solid {C["line"]}; width: fit-content; max-width: 100%; overflow-x: auto;
  backdrop-filter: blur(10px); margin-bottom: .6rem;
}}
[data-testid="stTabs"] [role="tablist"] > :not([role="tab"]) {{ display: none; }}
[data-testid="stTabs"] [role="tablist"]::after, [data-testid="stTabs"] [role="tablist"]::before {{ display: none; }}
[data-testid="stTabs"] > div:first-child {{ border-bottom: none !important; box-shadow: none !important; }}
[data-testid="stTab"] {{
  height: 2.3rem; padding: 0 1.05rem !important; border-radius: 999px; background: transparent;
  color: {C["muted"]}; font-weight: 600; white-space: nowrap; border: none !important;
}}
[data-testid="stTab"] p {{ font-size: .88rem; font-weight: 600; }}
[data-testid="stTab"][aria-selected="true"] {{ background: {C["roast"]}; color: #fff; }}
/* Garis bawah indikator bawaan (react-aria) dobel dengan pill aktif dan mencuat dari sudut bulat */
[data-testid="stTabs"] .react-aria-SelectionIndicator {{ display: none !important; }}
[data-testid="stTab"][aria-selected="true"] p {{ color: #fff; }}
[data-testid="stTab"]:hover p {{ color: {C["roast"]}; }}
[data-testid="stTab"][aria-selected="true"]:hover p {{ color: #fff; }}
[data-testid="stTab"]:focus-visible {{ outline: 2px solid {C["caramel"]}; outline-offset: 2px; }}

/* Toolbar Plotly tidak menutupi judul kartu */
.modebar-container {{ display: none !important; }}

/* Kepala halaman */
h1#dashboard-penjualan-prakiraan-permintaan, .block-container h1 {{
  font-size: 2.15rem; font-weight: 800; letter-spacing: -.03em; color: {C["espresso"]};
  line-height: 1.1; padding: .1rem 0 .2rem;
}}
.topbar {{ display:flex; align-items:center; justify-content:space-between; margin-bottom: 1.2rem; }}
.brand {{ display:flex; align-items:center; gap:.6rem; font-weight:800; font-size:1.05rem; color:{C["espresso"]}; }}
.brand small {{ display:block; font-weight:500; font-size:.76rem; color:{C["muted"]}; }}
.chips {{ display:flex; flex-wrap:wrap; gap:.45rem; justify-content:flex-end; }}
.chip {{
  display:inline-flex; align-items:center; gap:.45rem; padding:.42rem .8rem; border-radius:999px;
  background: rgba(255,255,255,.78); border:1px solid {C["line"]}; font-size:.8rem; font-weight:600; color:{C["espresso"]};
}}
.chip.dark {{ background:{C["roast"]}; color:#fff; border-color:{C["roast"]}; }}
.dot {{ width:.5rem; height:.5rem; border-radius:50%; background:{C["leaf"]}; display:inline-block; flex:none; }}
.dot.warn {{ background:{C["caramel"]}; }} .dot.bad {{ background:{C["cherry"]}; }}
.lede {{ color:{C["muted"]}; font-size:.95rem; margin:-.2rem 0 .1rem; max-width: 62ch; }}

/* Judul kartu */
.card-h {{ display:flex; align-items:baseline; justify-content:space-between; gap:.5rem; margin-bottom:.15rem; }}
.card-h b {{ font-size:.98rem; color:{C["espresso"]}; }}
.card-h span {{ font-size:.78rem; color:{C["muted"]}; }}
.chart-h {{ font-size:.98rem; font-weight:700; color:{C["espresso"]}; line-height:1.3; margin:.1rem 0 -.4rem; }}

/* Insight */
.insight {{ padding:.7rem 0 .75rem; border-bottom:1px dashed {C["line"]}; font-size:.88rem; line-height:1.5; color:#4A3426; }}
.insight:last-child {{ border-bottom:none; padding-bottom:1.5rem; }}
.insight .ins-h {{ display:flex; align-items:center; gap:.5rem; font-weight:700; color:{C["espresso"]}; margin-bottom:.2rem; }}
.insight .act {{ display:block; margin-top:.3rem; color:{C["roast"]}; font-weight:600; }}

/* Tabel status (riwayat run, drift) */
.tbl {{ width:100%; border-collapse:separate; border-spacing:0; font-size:.84rem; }}
.tbl th {{ text-align:left; font-weight:600; color:{C["muted"]}; padding:.55rem .6rem; border-bottom:1px solid {C["line"]}; }}
.tbl td {{ padding:.6rem .6rem; border-bottom:1px solid #F3ECE4; color:{C["espresso"]}; }}
.tbl tr:last-child td {{ border-bottom:none; }}
.tbl td.num {{ text-align:right; font-variant-numeric: tabular-nums; }}
.pill {{ display:inline-block; padding:.15rem .6rem; border-radius:999px; font-size:.74rem; font-weight:700; }}
.pill.ok {{ background:#E6EEDC; color:#4C6634; }}
.pill.warn {{ background:#F6E7D4; color:#8A5A26; }}
.pill.bad {{ background:#F6DED8; color:{C["cherry"]}; }}

/* Sidebar */
[data-testid="stSidebar"] {{ border-right:1px solid {C["line"]}; }}
[data-testid="stSidebar"] [data-baseweb="tag"] {{ background:{C["crema"]} !important; border-radius:999px !important; max-width:100% !important; }}
[data-testid="stSidebar"] [data-baseweb="tag"] span {{ max-width:none !important; overflow:visible !important; text-overflow:clip !important; }}
[data-testid="stSidebar"] [data-baseweb="tag"] span {{ color:{C["roast"]} !important; font-weight:600; }}
.sb-brand {{ font-weight:800; font-size:1.05rem; color:{C["espresso"]}; margin:.2rem 0 .1rem; }}
.sb-note {{ font-size:.8rem; color:{C["muted"]}; margin-bottom:.6rem; }}

/* Responsif: baris kolom boleh turun baris. Lebar minimum memakai rem, jadi titik patah ikut
   bergeser saat pengguna zoom in/out di browser maupun mengubah ukuran huruf di ponsel. */
[class*="st-key-row"] [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap !important; row-gap: 1rem; }}
[class*="st-key-row"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ flex-grow: 1 !important; }}
[class*="st-key-rowkpi"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ min-width: min(100%, 9.25rem) !important; }}
@media (min-width: 600px) {{ [class*="st-key-rowkpi"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ min-width: 10rem !important; }} }}
[data-testid="stMetricLabel"] p {{ overflow-wrap: anywhere; }}
[class*="st-key-rowchart"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ min-width: min(100%, 18rem) !important; }}
.tbl-wrap {{ width:100%; overflow-x:auto; -webkit-overflow-scrolling:touch; scrollbar-width: thin; scrollbar-color: #D9C4AC transparent; }}
.tbl-wrap::-webkit-scrollbar {{ height: 6px; }}
.tbl-wrap::-webkit-scrollbar-button {{ display: none; width: 0; height: 0; }}
.tbl-wrap::-webkit-scrollbar-track {{ background: transparent; }}
.tbl-wrap::-webkit-scrollbar-thumb {{ background: #D9C4AC; border-radius: 999px; }}
/* Tab bar: scrollbar bawaan Windows (panah < > dan jalur putih) disembunyikan; geser tetap bisa lewat sentuh/trackpad */
[data-testid="stTabs"] [role="tablist"] {{ scrollbar-width: none; -ms-overflow-style: none; }}
[data-testid="stTabs"] [role="tablist"]::-webkit-scrollbar {{ display: none; width: 0; height: 0; }}
/* Tombol geser tab bawaan Streamlit: gradasi kotak diganti tombol bulat kecil di dalam pill */
[data-testid="stTabsScrollLeft"], [data-testid="stTabsScrollRight"] {{
  background: #fff !important; width: 2.1rem !important; height: 2.1rem !important; top: .62rem !important;
  border-radius: 999px !important; border: 1px solid {C["line"]} !important; color: {C["roast"]} !important;
  box-shadow: 0 2px 8px -2px rgba(92,58,36,.25) !important; display: flex; align-items: center; justify-content: center;
}}
[data-testid="stTabsScrollLeft"] {{ left: 0 !important; right: auto !important; }}
/* Panah tidak boleh menutupi teks tab: beri ruang hanya di sisi yang sedang menampilkan tombol */
/* Area scroll tab dipersempit dengan margin (bukan padding) supaya teks yang tergeser tidak lewat di bawah tombol */
[data-testid="stTabs"]:has([data-testid="stTabsScrollLeft"]) [role="tablist"] {{ margin-left: 2.6rem !important; }}
[data-testid="stTabs"]:has([data-testid="stTabsScrollRight"]) [role="tablist"] {{ margin-right: 2.6rem !important; }}
[data-testid="stTabs"]:has([data-testid="stTabsScrollLeft"]) [role="tablist"],
[data-testid="stTabs"]:has([data-testid="stTabsScrollRight"]) [role="tablist"] {{ width: auto !important; max-width: none !important; }}
[data-testid="stTabsScrollRight"] {{ right: 0 !important; left: auto !important; }}
[data-testid="stTabsScrollLeft"]:hover, [data-testid="stTabsScrollRight"]:hover {{ background: {C["crema"]} !important; }}
[data-testid="stTabsScrollLeft"]:focus-visible, [data-testid="stTabsScrollRight"]:focus-visible {{ outline: 2px solid {C["caramel"]}; outline-offset: 2px; }}
.tbl td, .tbl th {{ white-space: nowrap; }}
.js-plotly-plot, .plot-container {{ touch-action: pan-y pinch-zoom; }}
img, svg {{ max-width: 100%; }}
.block-container h1 {{ font-size: clamp(1.45rem, 1.1rem + 1.6vw, 2.15rem) !important; overflow-wrap: anywhere; }}
[data-testid="stMetricValue"] {{ font-size: clamp(1.1rem, .85rem + 1vw, 1.5rem) !important; }}
[data-testid="stMetricValue"] .stMarkdownEllipsis, [data-testid="stMetricValue"] p {{ white-space: nowrap !important; }}
/* Target sentuh minimal ~44px (WCAG 2.5.5) */
[data-testid="stTab"] {{ min-height: 2.75rem; }}
@media (pointer: coarse) {{ [data-baseweb="tag"] span[role="presentation"] {{ padding: .3rem; }} }}
/* Blur kaca berat untuk GPU ponsel (scroll patah-patah, area kosong saat repaint): ganti kartu solid */
@media (pointer: coarse), (max-width: 760px) {{
  [data-testid="stMetric"], [class*="st-key-card"], [data-testid="stTabs"] [role="tablist"] {{
    backdrop-filter: none !important; -webkit-backdrop-filter: none !important; background: rgba(255,255,255,.94) !important;
  }}
}}

@media (max-width: 760px) {{
  .topbar {{ flex-direction:column; align-items:flex-start; gap:.6rem; }}
  .chips {{ justify-content:flex-start; }}
  .block-container {{ padding-left: 1rem; padding-right: 1rem; padding-top: 3.2rem; }}
  [data-testid="stTabs"] [role="tablist"] {{ width: 100%; scroll-snap-type: x proximity; }}
  [data-testid="stTab"] {{ scroll-snap-align: start; padding: 0 .85rem !important; }}
  [class*="st-key-card"] {{ padding: .85rem .8rem 1rem; }}
}}
@media (prefers-reduced-motion: reduce) {{ * {{ transition:none !important; animation:none !important; }} }}
</style>""", unsafe_allow_html=True)

LOGO_FILE = ROOT / "dashboard" / "assets" / "logo_marcapada.svg"
BEAN = (f"<span style='display:inline-flex;width:44px;height:44px;flex:none;align-items:center;justify-content:center;"
        f"background:#fff;border-radius:11px;box-shadow:0 1px 3px rgba(60,40,30,.12)'>"
        f"<img src='data:image/svg+xml;base64,{base64.b64encode(LOGO_FILE.read_bytes()).decode()}' "
        f"width='36' height='36' alt='Logo Marcapada'></span>")


@st.cache_data(ttl=600)
def q(sql: str) -> pd.DataFrame:
    return read_sql(sql, role="bi")


@st.cache_resource
def ml_model(path: str) -> dict:
    """Artefak model terpilih (pickle XGBoost), dimuat sekali per proses."""
    from marcapada.ml.predict import load_artifact
    return load_artifact(path)


@st.cache_data(ttl=600)
def ml_future_features() -> pd.DataFrame:
    """Fitur 7 hari ke depan untuk semua cabang, dibangun dari mart.hourly_store (role bi)."""
    from marcapada.ml.predict import future_features, load_panel
    return future_features(load_panel("bi"))


def rupiah(x: float) -> str:
    if abs(x) >= 1e9:
        return f"Rp{x/1e9:,.2f} M".replace(",", "X").replace(".", ",").replace("X", ".")
    if abs(x) >= 1e6:
        return f"Rp{x/1e6:,.1f} jt".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"Rp{x:,.0f}".replace(",", ".")


def num(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def pct_delta(series: pd.Series) -> str | None:
    """Perubahan bulan terakhir terhadap bulan sebelumnya, format Indonesia."""
    s = series[series > 0]
    if len(s) < 2:
        return None
    return f"{(s.iloc[-1] / s.iloc[-2] - 1) * 100:+.1f}%".replace(".", ",")


def style(fig: go.Figure, height: int = 320, legend: bool = True) -> go.Figure:
    """Gaya grafik seragam: latar transparan, grid halus, judul rata kiri."""
    fig.update_layout(
        height=height, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", separators=",.",
        font=dict(family=FONT, size=12, color=C["muted"]),
        title=dict(x=0, xanchor="left", y=.97, font=dict(size=15, color=C["espresso"], family=FONT)),
        margin=dict(t=46, b=8, l=4, r=4), showlegend=legend,
        legend=dict(orientation="h", y=-.22, x=0, title_text="", font=dict(size=11)),
        hoverlabel=dict(bgcolor="white", bordercolor=C["line"], font=dict(family=FONT, color=C["espresso"])),
        dragmode=False, hoverdistance=30, autosize=True,
    )
    fig.update_xaxes(showgrid=False, linecolor=C["line"], tickcolor=C["line"], title_font=dict(size=11), automargin=True)
    fig.update_yaxes(gridcolor=C["line"], zeroline=False, linecolor="rgba(0,0,0,0)", title_font=dict(size=11), automargin=True)
    return fig


# Interaksi grafik yang sama di mouse dan layar sentuh: tooltip lewat hover/ketuk, klik legenda untuk
# menyembunyikan seri, klik ganda legenda untuk mengisolasi. Drag-zoom & scroll-zoom dimatikan agar
# menggeser halaman di ponsel tidak "tersangkut" di dalam grafik.
PLOTLY_CONFIG = {"displayModeBar": False, "scrollZoom": False, "doubleClick": False, "responsive": True}


def chart(fig: go.Figure, parent=st) -> None:
    # Judul SVG Plotly tidak bisa turun baris dan terpotong di layar sempit/zoom besar, jadi judul
    # dipindah ke heading HTML. Teksnya tetap disimpan di layout.meta agar bisa dibaca pengujian.
    title = fig.layout.title.text
    if title:
        parent.markdown(f"<div class='chart-h'>{title}</div>", unsafe_allow_html=True)
        fig.update_layout(title_text=None, meta={"title": title}, margin_t=12)
    parent.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)


_row_seq = iter(range(1000))


def cols(spec, kind: str = "chart", parent=st):
    """Baris kolom yang boleh turun baris (wrap) saat layar sempit atau di-zoom.

    kind="kpi": kartu minimal ~12rem; kind="chart": kartu minimal ~21rem. Karena memakai rem,
    titik patah ikut bergeser saat pengguna memperbesar/memperkecil tampilan browser.
    """
    return parent.container(key=f"row{kind}_{next(_row_seq)}").columns(spec, gap="medium")


def card_head(title: str, note: str = "") -> None:
    st.markdown(f"<div class='card-h'><b>{html.escape(title)}</b><span>{html.escape(note)}</span></div>",
                unsafe_allow_html=True)


def insight(title: str, body: str, action: str, tone: str = "") -> str:
    return (f"<div class='insight'><div class='ins-h'><span class='dot {tone}'></span>{title}</div>"
            f"{body}<span class='act'>{action}</span></div>")


def pill(status: str) -> str:
    s = str(status).upper()
    tone = "ok" if s in {"SUCCESS", "PASS", "STABIL", "STABLE"} else "bad" if s in {"FAILED", "FAIL", "DRIFT"} else "warn"
    return f"<span class='pill {tone}'>{html.escape(str(status))}</span>"


daily = q("SELECT * FROM mart.sales_daily_store")
daily["full_date"] = pd.to_datetime(daily["full_date"])

# ------------------------------------------------------------------ sidebar filter
st.sidebar.markdown(f"<div class='brand' style='margin:.2rem 0 .3rem'>{BEAN}<div>Marcapada"
                    "<small>Filter data</small></div></div>", unsafe_allow_html=True)
st.sidebar.markdown("<div class='sb-note'>Tiga cabang di Kalimantan Selatan. Nilai dalam Rupiah, jam dalam WITA.</div>",
                    unsafe_allow_html=True)
stores = sorted(daily.store_name.unique())
sel_store = st.sidebar.multiselect("Cabang", stores, default=stores, format_func=lambda s: s.replace("Marcapada ", ""))
dmin, dmax = daily.full_date.min().date(), daily.full_date.max().date()
rng = st.sidebar.date_input("Rentang tanggal", (dmin, dmax), min_value=dmin, max_value=dmax)
cats = q("SELECT DISTINCT product_category FROM dw.dim_product ORDER BY 1").product_category.tolist()
sel_cat = st.sidebar.multiselect("Kategori produk", cats, default=cats)
runs = q("SELECT status, finished_at FROM ops.v_run_summary WHERE finished_at IS NOT NULL ORDER BY run_id DESC LIMIT 1")

range_ok = isinstance(rng, tuple) and len(rng) == 2
d0, d1 = (rng if range_ok else (dmin, dmax))
f = daily[daily.store_name.isin(sel_store) & daily.full_date.between(pd.Timestamp(d0), pd.Timestamp(d1))].copy()
store_list = "','".join(sel_store) or "-"
cat_list = "','".join(sel_cat) or "-"
cat_filtered = 0 < len(sel_cat) < len(cats)
if cat_filtered:
    # Filter kategori berlaku juga untuk KPI, tren, donat, dan pola hari: angka harian dihitung ulang
    # dari mart.product_daily (grain produk-cabang-hari) hanya untuk kategori terpilih.
    pc = q(f"""SELECT full_date, store_name, SUM(transactions) transactions, SUM(quantity) quantity,
                      SUM(revenue_idr) revenue_idr
               FROM mart.product_daily WHERE store_name IN ('{store_list}') AND product_category IN ('{cat_list}')
               AND full_date BETWEEN '{d0}' AND '{d1}' GROUP BY 1, 2""")
    pc["full_date"] = pd.to_datetime(pc.full_date)
    f = (f.drop(columns=["transactions", "quantity", "revenue_idr"])
          .merge(pc, on=["full_date", "store_name"], how="left")
          .fillna({"transactions": 0, "quantity": 0, "revenue_idr": 0}))
for col in ("transactions", "quantity", "revenue_idr"):
    f[col] = f[col].astype(float)

# ------------------------------------------------------------------ kepala halaman
if not runs.empty:
    ok_run = str(runs.status[0]).upper() == "SUCCESS"
    run_chip = (f"<span class='chip'><span class='dot {'' if ok_run else 'bad'}'></span>Pipeline {str(runs.status[0]).lower()} · "
                f"{pd.to_datetime(runs.finished_at[0]):%d-%m-%Y %H:%M}</span>")
else:
    run_chip = "<span class='chip'><span class='dot warn'></span>Belum ada run pipeline</span>"
st.markdown(f"<div class='topbar'><div class='brand'>{BEAN}<div>Coffee Shop Marcapada<small>Banjarmasin · Banjarbaru · "
            f"Kotabaru</small></div></div><div class='chips'>{run_chip}"
            f"<span class='chip dark'>{d0:%d %b %Y} – {d1:%d %b %Y}</span></div></div>", unsafe_allow_html=True)

st.title("Dashboard Penjualan & Prakiraan Permintaan")
st.markdown("<p class='lede'>Penjualan tiga cabang dan prakiraan permintaan per jam, dibaca langsung dari data "
            "warehouse dan hasil model.</p>", unsafe_allow_html=True)
st.caption(f"Coffee Shop Marcapada · {d0:%d %b %Y} – {d1:%d %b %Y} · sumber: Data Warehouse (mart) & hasil ML")
if not range_ok:
    st.info("Rentang tanggal belum lengkap: pilih tanggal akhir. Sementara ditampilkan seluruh periode data.")
if not sel_store:
    st.warning("Pilih minimal satu cabang pada filter **Cabang** untuk menampilkan data.")
    st.stop()
if not sel_cat:
    st.warning("Pilih minimal satu kategori pada filter **Kategori produk** untuk menampilkan data.")
    st.stop()
if cat_filtered:
    st.caption(f"Filter kategori aktif ({len(sel_cat)} dari {len(cats)}): KPI dan grafik dihitung hanya untuk "
               f"{', '.join(sel_cat)}. Pola per jam dan prakiraan tetap mencakup semua kategori.")

tab1, tab2, tab3, tab4, tab_sim, tab5 = st.tabs(["Ringkasan", "Pola Jam & Hari", "Produk & Segmen", "Prakiraan & Staf",
                                                  "Simulasi Prakiraan", "Kesehatan Data"])

# ------------------------------------------------------------------ TAB 1
with tab1:
    rev, trx, qty = f.revenue_idr.sum(), f.transactions.sum(), f.quantity.sum()
    m = f.assign(month=f.full_date.dt.to_period("M")).groupby("month").revenue_idr.sum()
    growth = (m.iloc[-1] / m.iloc[0] - 1) * 100 if len(m) > 1 else 0
    mo = f.assign(month=f.full_date.dt.to_period("M")).groupby("month").agg(
        r=("revenue_idr", "sum"), t=("transactions", "sum"), u=("quantity", "sum"))
    wk_all = f.assign(minggu=f.full_date.dt.to_period("W").dt.start_time).groupby("minggu").agg(
        r=("revenue_idr", "sum"), t=("transactions", "sum"), u=("quantity", "sum"), hari=("full_date", "nunique"))
    if (wk_all.hari == 7).sum() >= 2:
        wk_all = wk_all[wk_all.hari == 7]
    spark_r, spark_t, spark_u = wk_all.r.round().tolist(), wk_all.t.tolist(), wk_all.u.tolist()
    spark_tk = (wk_all.r / wk_all.t.where(wk_all.t > 0)).fillna(0).round().tolist()
    ticket_mo = (mo.r / mo.t.where(mo.t > 0)).fillna(0)
    hint = "Panah: perubahan bulan terakhir dibanding bulan sebelumnya. Grafik kecil: tren mingguan."
    c1, c2, c3, c4, c5 = cols(5, "kpi")
    c1.metric("Total pendapatan", rupiah(rev), delta=pct_delta(mo.r), help=hint,
              border=True, chart_data=spark_r, chart_type="area")
    c2.metric("Transaksi", num(trx), delta=pct_delta(mo.t), help=hint,
              border=True, chart_data=spark_t, chart_type="bar")
    c3.metric("Unit terjual", num(qty), delta=pct_delta(mo.u), help=hint,
              border=True, chart_data=spark_u, chart_type="area")
    c4.metric("Rata-rata per transaksi", rupiah(rev / max(trx, 1)), delta=pct_delta(ticket_mo), help=hint,
              border=True, chart_data=spark_tk, chart_type="line")
    c5.metric("Pertumbuhan bulan awal→akhir", f"{growth:,.1f}%".replace(".", ","), border=True,
              chart_data=mo.r.round().tolist() if len(mo) > 1 else None, chart_type="bar",
              help="Pendapatan bulan terakhir dibanding bulan pertama pada rentang terpilih.")

    left, right = cols([2, 1])
    wk = f.assign(minggu=f.full_date.dt.to_period("W").dt.start_time).groupby(["minggu", "store_name"], as_index=False).agg(
        revenue_idr=("revenue_idr", "sum"), hari=("full_date", "nunique"))
    wk = wk[wk.hari == 7]  # hanya minggu lengkap (minggu parsial di awal/akhir periode menyesatkan)
    with left.container(border=True, key="card_trend"):
        fig = px.line(wk.assign(jt=wk.revenue_idr / 1e6), x="minggu", y="jt", color="store_name", color_discrete_map=PALETTE,
                      markers=True, line_shape="spline",
                      labels={"minggu": "", "jt": "Pendapatan (Rp juta)", "store_name": "Cabang"},
                      title="Tren pendapatan mingguan per cabang (minggu lengkap)")
        fig.update_traces(line=dict(width=2.6), marker=dict(size=5),
                          hovertemplate="%{x|%d %b %Y}<br>Rp%{y:,.1f} juta<extra>%{fullData.name}</extra>")
        style(fig, 330).update_yaxes(tickformat=",.0f")
        chart(fig)
    share = f.groupby("store_name", as_index=False).revenue_idr.sum()
    with right.container(border=True, key="card_share"):
        fig2 = px.pie(share, names="store_name", values="revenue_idr", hole=.56, color="store_name",
                      color_discrete_map=PALETTE, title="Kontribusi pendapatan cabang")
        fig2.update_traces(textinfo="percent", textposition="inside", textfont=dict(color="white", size=12), sort=False,
                           insidetextorientation="horizontal",
                           marker=dict(line=dict(color="white", width=3)),
                           hovertemplate="%{label}<br>%{percent}<extra></extra>")
        fig2.add_annotation(text=f"<b>{rupiah(float(share.revenue_idr.sum()))}</b><br><span style='font-size:11px'>total</span>",
                            showarrow=False, font=dict(size=15, color=C["espresso"], family=FONT))
        style(fig2, 330)
        fig2.update_layout(legend=dict(y=-.08))
        chart(fig2)

    cat = q(f"""SELECT product_category, SUM(revenue_idr) revenue_idr FROM mart.product_daily
               WHERE store_name IN ('{store_list}') AND product_category IN ('{cat_list}')
               AND full_date BETWEEN '{d0}' AND '{d1}' GROUP BY 1 ORDER BY 2""")
    hs_all = q(f"""SELECT hour_key, SUM(transactions) trx FROM mart.hourly_store WHERE store_name IN ('{store_list}')
                   AND full_date BETWEEN '{d0}' AND '{d1}' GROUP BY 1""")
    peak = hs_all[hs_all.hour_key.between(7, 10)].trx.sum() / max(hs_all.trx.sum(), 1) * 100
    tk = mo[mo.t > 0]
    multi_month = len(tk) > 1
    trx_growth = (tk.t.iloc[-1] / tk.t.iloc[0] - 1) * 100 if multi_month else 0
    tchg = ((tk.r.iloc[-1] / tk.t.iloc[-1]) / (tk.r.iloc[0] / tk.t.iloc[0]) - 1) * 100 if multi_month else 0

    ins_col, cat_col = cols([1, 1.4])
    with ins_col.container(border=True, key="card_insight"):
        card_head("Insight & rekomendasi", "dihitung dari filter aktif")
        parts = [insight("Jam sibuk", f"{peak:.1f}% transaksi terjadi pukul 07.00–10.59.",
                         "Tambah barista dan siapkan stok espresso/bakery sebelum 07.00; lihat tab Prakiraan & Staf.")]
        if multi_month:
            parts.append(insight("Pertumbuhan dari volume",
                                 f"Jumlah transaksi naik {trx_growth:,.0f}% dari bulan pertama ke bulan terakhir, "
                                 f"sementara nilai per transaksi berubah {tchg:+.1f}%.",
                                 "Fokus pada kapasitas layanan (antrean) dan program upsell/bundling."))
        else:
            parts.append(insight("Pertumbuhan", "Rentang tanggal kurang dari dua bulan, sehingga pertumbuhan bulanan "
                                 "belum dapat dihitung.", "Perluas rentang tanggal minimal dua bulan.", "warn"))
        pct = (share.set_index("store_name").revenue_idr.astype(float) / max(float(share.revenue_idr.sum()), 1) * 100)
        if len(pct) > 1:
            spread = pct.max() - pct.min()
            spread_txt = f"{spread:.1f}".replace(".", ",")
            porsi = ", ".join(f"{n.replace('Marcapada ', '')} {v:.1f}%".replace(".", ",")
                              for n, v in pct.sort_values(ascending=False).items())
            if spread <= 5:  # selisih porsi terbesar-terkecil <= 5 poin persentase dianggap seimbang
                parts.append(insight("Cabang seimbang", f"Porsi pendapatan {porsi} (selisih {spread_txt} poin).",
                                     "Standar operasional dan target KPI dapat diseragamkan; evaluasi per cabang "
                                     "memakai prakiraan, bukan rata-rata."))
            else:
                parts.append(insight("Cabang tidak seimbang", f"Porsi pendapatan {porsi} (selisih {spread_txt} poin).",
                                     "Telusuri penyebab di cabang terendah sebelum menyeragamkan target.", "warn"))
        else:
            parts.append(insight("Perbandingan cabang", "Saat ini hanya satu cabang dipilih.",
                                 "Pilih dua cabang atau lebih untuk membandingkan porsi pendapatan.", "warn"))
        st.markdown("".join(parts), unsafe_allow_html=True)
    with cat_col.container(border=True, key="card_category"):
        fig3 = px.bar(cat.assign(jt=cat.revenue_idr.astype(float) / 1e6), x="jt", y="product_category", orientation="h",
                      title="Pendapatan per kategori", color_discrete_sequence=[C["roast"]],
                      labels={"jt": "Pendapatan (Rp juta)", "product_category": ""})
        fig3.update_traces(marker_cornerradius=6, hovertemplate="%{y}: Rp%{x:,.1f} juta<extra></extra>")
        style(fig3, 340, legend=False).update_xaxes(tickformat=",.0f", showgrid=True, gridcolor=C["line"])
        fig3.update_yaxes(gridcolor="rgba(0,0,0,0)")
        chart(fig3)

# ------------------------------------------------------------------ TAB 2
with tab2:
    hs = q(f"""SELECT day_of_week, day_name_id, hour_key, AVG(quantity) qty, AVG(transactions) trx
               FROM mart.hourly_store WHERE store_name IN ('{store_list}') AND full_date BETWEEN '{d0}' AND '{d1}'
               GROUP BY 1,2,3""")
    piv = hs.pivot_table(index=["day_of_week", "day_name_id"], columns="hour_key", values="trx").sort_index()
    with st.container(border=True, key="card_heatmap"):
        fig = go.Figure(go.Heatmap(
            z=piv.values, x=[f"{h:02d}:00" for h in piv.columns], y=[i[1] for i in piv.index], xgap=3, ygap=3,
            colorscale=[[0, "#FBF6F0"], [.35, "#E9CFA9"], [.7, C["caramel"]], [1, C["roast"]]],
            colorbar=dict(title="trx/jam", thickness=10, outlinewidth=0),
            hovertemplate="%{y} %{x}<br>%{z:.1f} transaksi/jam<extra></extra>"))
        fig.update_layout(title="Rata-rata transaksi per jam per hari (per cabang)")
        style(fig, 360, legend=False).update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
        chart(fig)
    a, b = cols(2)
    hr = q(f"""SELECT store_name, hour_key, AVG(transactions) trx FROM mart.hourly_store
               WHERE store_name IN ('{store_list}') AND full_date BETWEEN '{d0}' AND '{d1}' GROUP BY 1,2""")
    with a.container(border=True, key="card_hourprofile"):
        fig = px.line(hr, x="hour_key", y="trx", color="store_name", color_discrete_map=PALETTE, markers=True,
                      line_shape="spline", labels={"hour_key": "Jam", "trx": "Transaksi rata-rata", "store_name": "Cabang"},
                      title="Profil jam per cabang")
        fig.update_traces(line=dict(width=2.4), marker=dict(size=5))
        style(fig, 330)
        chart(fig)
    dow = f.groupby(["day_of_week", "day_name_id"], as_index=False).agg(rev=("revenue_idr", "mean"))
    with b.container(border=True, key="card_dow"):
        dsort = dow.sort_values("day_of_week")
        top_day = dsort.rev.max() if not dsort.empty else 0
        fig = px.bar(dsort.assign(jt=dsort.rev / 1e6), x="day_name_id", y="jt",
                     labels={"day_name_id": "", "jt": "Rata-rata pendapatan harian (Rp juta)"},
                     title="Rata-rata pendapatan per hari")
        fig.update_traces(marker_color=[C["roast"] if v == top_day else "#E3C9A6" for v in dsort.rev],
                          marker_cornerradius=6, hovertemplate="%{x}: Rp%{y:,.1f} juta<extra></extra>")
        style(fig, 330, legend=False).update_yaxes(tickformat=",.0f")
        chart(fig)

# ------------------------------------------------------------------ TAB 3
with tab3:
    top = q(f"""SELECT product_name, product_category, SUM(revenue_idr) revenue_idr, SUM(quantity) qty
                FROM mart.product_daily WHERE store_name IN ('{store_list}') AND product_category IN ('{cat_list}')
                AND full_date BETWEEN '{d0}' AND '{d1}' GROUP BY 1,2 ORDER BY 3 DESC LIMIT 10""")
    a, b = cols([1.1, 1])
    with a.container(border=True, key="card_topproducts"):
        fig = px.bar(top.iloc[::-1].assign(jt=lambda d: d.revenue_idr.astype(float) / 1e6), x="jt", y="product_name",
                     color="product_category", orientation="h", title="10 produk pendapatan tertinggi",
                     color_discrete_sequence=KOPI,
                     labels={"jt": "Pendapatan (Rp juta)", "product_name": "", "product_category": "Kategori"})
        fig.update_traces(marker_cornerradius=5, hovertemplate="%{y}: Rp%{x:,.1f} juta<extra></extra>")
        style(fig, 400).update_xaxes(tickformat=",.0f", showgrid=True, gridcolor=C["line"])
        fig.update_yaxes(gridcolor="rgba(0,0,0,0)")
        chart(fig)
    cl = q("""SELECT c.cluster_label, p.product_name, p.product_category, c.revenue_idr, c.quantity, c.avg_price_idr,
                     c.morning_share, c.daily_cv FROM ml.product_cluster c JOIN dw.dim_product p USING (product_key)""")
    with b.container(border=True, key="card_kmeans"):
        fig = px.scatter(cl, x="quantity", y="avg_price_idr", color="cluster_label", size="revenue_idr", log_x=True, log_y=True,
                         hover_name="product_name", title="Segmentasi produk (K-Means)", color_discrete_sequence=SEGMEN,
                         labels={"quantity": "Unit terjual (log)", "avg_price_idr": "Harga rata-rata Rp (log)", "cluster_label": "Segmen"})
        fig.update_traces(marker=dict(line=dict(color="white", width=1), opacity=.85))
        style(fig, 400).update_layout(legend=dict(y=-.3, font=dict(size=10)))
        fig.update_xaxes(showgrid=True, gridcolor=C["line"], dtick=1, tickformat=",.0f")
        fig.update_yaxes(dtick=1, tickformat=",.0f")
        chart(fig)
    seg = cl.groupby("cluster_label").agg(produk=("product_name", "count"), pendapatan=("revenue_idr", "sum"),
                                          porsi_pagi=("morning_share", "mean")).reset_index()
    seg["pendapatan"] = seg.pendapatan.map(rupiah)
    seg["porsi_pagi"] = (seg.porsi_pagi * 100).round(1).astype(str) + "%"
    with st.container(border=True, key="card_segments"):
        card_head("Ringkasan segmen produk", "hasil clustering K-Means pada seluruh periode")
        st.dataframe(seg.rename(columns={"cluster_label": "Segmen", "produk": "Jumlah produk", "pendapatan": "Pendapatan",
                                         "porsi_pagi": "Porsi pagi"}), hide_index=True, width="stretch")

# ------------------------------------------------------------------ TAB 4
with tab4:
    mm = q("""SELECT r.model_name, m.split_name, m.metric_name, m.metric_value, r.is_selected
              FROM ml.model_metric m JOIN ml.model_registry r USING (model_id)""")
    sel = mm[mm.is_selected].model_name.iloc[0] if not mm.empty else "-"
    tm = mm[(mm.model_name == sel) & (mm.split_name == "test")].set_index("metric_name").metric_value
    base = mm[(mm.model_name == "B1_seasonal_naive") & (mm.split_name == "test")].set_index("metric_name").metric_value
    c1, c2, c3, c4 = cols(4, "kpi")
    c1.metric("Model terpilih", sel.replace("_", " "), border=True,
              help="Dipilih otomatis berdasarkan WAPE hold-out terkecil.")
    c2.metric("WAPE hold-out (per jam)", f"{tm.get('WAPE', 0):.1f}%".replace(".", ","), border=True,
              delta=f"{tm.get('WAPE', 0) - base.get('WAPE', 0):.1f} poin vs baseline".replace(".", ","), delta_color="inverse")
    c3.metric("MAE (unit/jam)", f"{tm.get('MAE', 0):.2f}".replace(".", ","), border=True)
    c4.metric("R²", f"{tm.get('R2', 0):.3f}".replace(".", ","), border=True)
    fv = q(f"""SELECT forecast_type, forecast_date, store_name, SUM(actual_qty) actual, SUM(predicted_qty) pred
               FROM mart.forecast_vs_actual WHERE store_name IN ('{store_list}') GROUP BY 1,2,3 ORDER BY 2""")
    fv["forecast_date"] = pd.to_datetime(fv.forecast_date)
    agg = fv.groupby(["forecast_type", "forecast_date"], as_index=False)[["actual", "pred"]].sum(min_count=1)
    with st.container(border=True, key="card_forecast"):
        fig = go.Figure()
        bt = agg[agg.forecast_type == "backtest"]
        fu = agg[agg.forecast_type == "future"]
        if not fu.empty:
            fig.add_vrect(x0=fu.forecast_date.min() - pd.Timedelta(hours=12), x1=fu.forecast_date.max() + pd.Timedelta(hours=12),
                          fillcolor=C["crema"], opacity=.55, line_width=0, annotation_text="Prakiraan",
                          annotation_position="top left", annotation_font=dict(size=11, color=C["roast"]))
        fig.add_scatter(x=bt.forecast_date, y=bt.actual, name="Aktual", mode="lines+markers",
                        line=dict(color=C["espresso"], width=2.2), marker=dict(size=5))
        fig.add_scatter(x=bt.forecast_date, y=bt.pred, name="Prediksi (hold-out)", mode="lines",
                        line=dict(color=C["caramel"], dash="dash", width=2.2))
        fig.add_scatter(x=fu.forecast_date, y=fu.pred, name="Prakiraan 7 hari", mode="lines+markers",
                        line=dict(color=C["leaf"], width=2.6), marker=dict(size=6))
        fig.update_layout(title="Aktual vs prediksi unit terjual harian (cabang terpilih)", yaxis_title="Unit")
        style(fig, 350)
        chart(fig)
    a, b = cols([1, 1.15])
    comp = mm[(mm.split_name == "test") & (mm.metric_name == "WAPE")].sort_values("metric_value")
    with a.container(border=True, key="card_models"):
        fig = px.bar(comp, x="metric_value", y="model_name", orientation="h", color="is_selected",
                     color_discrete_map={True: C["roast"], False: "#E3C9A6"},
                     title="Perbandingan WAPE hold-out (lebih kecil lebih baik)",
                     labels={"metric_value": "WAPE (%)", "model_name": "", "is_selected": "Terpilih"})
        fig.update_traces(marker_cornerradius=5)
        style(fig, 340, legend=False).update_yaxes(autorange="reversed", gridcolor="rgba(0,0,0,0)")
        fig.update_xaxes(showgrid=True, gridcolor=C["line"])
        chart(fig)
    sp = q(f"""SELECT s.store_name, p.plan_date, p.hour_key, p.predicted_qty, p.recommended_barista
               FROM ml.staffing_plan p JOIN dw.dim_store s USING (store_key) WHERE s.store_name IN ('{store_list}')""")
    if not sp.empty:
        piv = sp.pivot_table(index="hour_key", columns="store_name", values="recommended_barista", aggfunc="max")
        piv.index = [f"{h:02d}:00" for h in piv.index]
        piv.columns = [c.replace("Marcapada ", "") for c in piv.columns]
        with b.container(border=True, key="card_staffing"):
            card_head("Rekomendasi barista maksimum per jam",
                      f"{pd.to_datetime(sp.plan_date.min()):%d}–{pd.to_datetime(sp.plan_date.max()):%d %b %Y}")
            st.dataframe(piv, width="stretch", height=300)

# ------------------------------------------------------------------ TAB SIMULASI (input -> model ML)
with tab_sim:
    reg = q("""SELECT model_name, artifact_path, test_end FROM ml.model_registry
               WHERE experiment = 'forecast_hourly' AND is_selected""")
    art_path = ROOT / str(reg.artifact_path.iloc[0]) if not reg.empty and reg.artifact_path.iloc[0] else None
    if art_path is None or not art_path.exists():
        st.warning("Berkas model terpilih belum tersedia. Jalankan pipeline ML (DAG Airflow) terlebih dahulu.")
    else:
        model_name = str(reg.model_name.iloc[0])
        art = ml_model(str(art_path))
        feats_all = ml_future_features()
        h0, h1 = feats_all.full_date.min().date(), feats_all.full_date.max().date()
        st.markdown(
            f"<p class='lede'>Isi skenario di bawah, lalu model <b>{html.escape(model_name.replace('_', ' '))}</b> "
            f"menghitung prakiraan unit terjual per jam dan jumlah barista yang dibutuhkan. Model dilatih dengan data "
            f"sampai {pd.Timestamp(art['trained_until']):%d %b %Y}, sehingga prakiraan tersedia untuk "
            f"{h0:%d}–{h1:%d %b %Y}.</p>", unsafe_allow_html=True)
        store_opts = sorted(feats_all.store_name.unique())
        with st.container(border=True, key="card_sim_form"):
            with st.form("form_simulasi"):
                card_head("Input skenario", "dihitung ulang oleh model setiap kali tombol ditekan")
                a1, a2 = st.columns(2)
                s_store = a1.selectbox("Cabang", store_opts, format_func=lambda s: s.replace("Marcapada ", ""), key="sim_store")
                s_date = a2.date_input("Tanggal prakiraan", h0, min_value=h0, max_value=h1, key="sim_date",
                                       help="Maksimal 7 hari setelah data terakhir, karena fitur lag model berjarak "
                                            "minimal 7 hari.")
                b1, b2 = st.columns(2)
                s_hours = b1.slider("Jam operasional", 6, 20, (6, 20), format="%d:00", key="sim_hours")
                s_cap = b2.number_input("Kapasitas 1 barista (unit per jam)", min_value=5, max_value=100, value=25,
                                        step=1, key="sim_cap", help="Asumsi operasional. Barista = pembulatan ke atas dari "
                                                     "prakiraan ÷ kapasitas, minimal 1.")
                s_chg = st.slider("Perubahan permintaan dibanding 4 minggu terakhir (%)", -50, 100, 0, step=5, key="sim_chg",
                                  help="Skenario what-if, misalnya +20% saat ada promosi. Nilai ini mengalikan fitur "
                                       "histori penjualan (lag 7–28 hari dan level 7 hari cabang) sebelum dimasukkan "
                                       "ke model.")
                submitted = st.form_submit_button("Hitung prakiraan", type="primary", key="sim_submit")
        if submitted:
            st.session_state["sim_input"] = (s_store, s_date, s_hours, int(s_cap), int(s_chg))
        if "sim_input" not in st.session_state:
            st.info("Pilih cabang, tanggal, dan skenario, lalu tekan **Hitung prakiraan**.")
        else:
            from marcapada.ml.predict import predict as ml_predict
            i_store, i_date, i_hours, i_cap, i_chg = st.session_state["sim_input"]
            rows = feats_all[(feats_all.store_name == i_store) & (feats_all.full_date == pd.Timestamp(i_date))
                             & feats_all.hour_key.between(i_hours[0], i_hours[1])]
            res = ml_predict(art, rows, demand_change_pct=i_chg, capacity=i_cap)
            base_res = ml_predict(art, rows, demand_change_pct=0, capacity=i_cap) if i_chg else res
            peak = res.loc[res.prediksi_unit.idxmax()]
            tot, tot0 = res.prediksi_unit.sum(), base_res.prediksi_unit.sum()
            k1, k2, k3, k4 = cols(4, "kpi")
            k1.metric("Prakiraan unit terjual", num(tot), border=True,
                      delta=(f"{(tot / tot0 - 1) * 100:+.1f}% vs skenario 0%".replace(".", ",") if i_chg else None))
            k2.metric("Jam tersibuk", f"{int(peak.hour_key):02d}:00", border=True,
                      help=f"Prakiraan {peak.prediksi_unit:.0f} unit pada jam ini.")
            k3.metric("Barista maksimum", f"{int(res.barista.max())} orang", border=True)
            k4.metric("Total jam kerja barista", f"{int(res.barista.sum())} jam", border=True)
            hari = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"][pd.Timestamp(i_date).weekday()]
            st.caption(f"Hasil untuk {i_store.replace('Marcapada ', '')}, {hari} {pd.Timestamp(i_date):%d %b %Y}, "
                       f"jam {i_hours[0]:02d}:00–{i_hours[1]:02d}:00, perubahan permintaan {i_chg:+d}%, "
                       f"kapasitas {i_cap} unit/barista/jam.")
            g1, g2 = cols([1.5, 1])
            with g1.container(border=True, key="card_sim_chart"):
                fig = go.Figure()
                fig.add_bar(x=res.hour_key, y=res.prediksi_unit, name=f"Prakiraan model ({i_chg:+d}%)",
                            marker_color=C["roast"], marker_cornerradius=5)
                fig.add_scatter(x=res.hour_key, y=res.baseline_unit, name="Rata-rata 4 minggu (baseline B2)",
                                mode="lines+markers", line=dict(color=C["caramel"], dash="dash", width=2))
                fig.update_layout(title="Prakiraan unit terjual per jam", yaxis_title="Unit", bargap=.25)
                fig.update_xaxes(tickvals=res.hour_key, ticktext=[f"{h:02d}" for h in res.hour_key], title_text="Jam")
                style(fig, 330)
                chart(fig)
            with g2.container(border=True, key="card_sim_table"):
                card_head("Kebutuhan barista per jam", f"kapasitas {i_cap} unit/jam")
                tbl = pd.DataFrame({"Jam": [f"{h:02d}:00" for h in res.hour_key],
                                    "Prakiraan (unit)": res.prediksi_unit.round(1).values,
                                    "Barista": res.barista.values})
                st.dataframe(tbl, hide_index=True, width="stretch", height=300)
            with st.expander("Cara model menghitung dan nilai fitur yang dipakai"):
                st.markdown(
                    f"1. Fitur dibangun dari histori penjualan di Data Warehouse (`mart.hourly_store`) dengan fungsi "
                    f"yang sama seperti saat pelatihan: kalender (jam, hari, tanggal gajian), lag penjualan jam yang "
                    f"sama 7/14/21/28 hari sebelumnya, dan level penjualan harian cabang 7 hari.\n"
                    f"2. Skenario {i_chg:+d}% mengalikan fitur histori dengan {1 + i_chg / 100:.2f}.\n"
                    f"3. Model XGBoost memprediksi **rasio** penjualan jam itu terhadap level cabang, lalu "
                    f"prakiraan = rasio × level.\n"
                    f"4. Barista = pembulatan ke atas dari prakiraan ÷ {i_cap}, minimal 1 orang.")
                show = res.drop(columns=["full_date", "store_name"]).rename(columns={"hour_key": "jam"})
                st.dataframe(show.round(3), hide_index=True, width="stretch")
            # Jam yang histori 28 hari lalunya kosong padahal minggu-minggu lain ada penjualan: model cenderung
            # membaca ini sebagai "cabang tutup" (lag_28d adalah fitur terpenting) sehingga prakiraan terlalu rendah.
            gap = res[(res.lag_28d == 0) & (res[["lag_7d", "lag_14d", "lag_21d"]].max(axis=1) > 0)]
            if not gap.empty:
                jam_gap = ", ".join(f"{int(h):02d}:00" for h in gap.hour_key)
                st.warning(f"Perhatikan jam {jam_gap}: penjualan pada jam yang sama 28 hari sebelumnya tercatat 0, "
                           f"padahal 7–21 hari sebelumnya ada penjualan. Model menjadikan nilai 28 hari lalu sebagai "
                           f"fitur terpenting, sehingga prakiraan di jam ini kemungkinan terlalu rendah. Bandingkan "
                           f"dengan garis baseline rata-rata 4 minggu.")
            if i_chg == 0:
                st.caption("Dengan skenario 0% dan kapasitas 25, hasil ini sama dengan rencana barista yang disimpan "
                           "pipeline di tab Prakiraan & Staf.")

# ------------------------------------------------------------------ TAB 5
with tab5:
    rs = q("SELECT run_id, trigger_type, status, started_at, duration_s, rows_ingested, rows_loaded, failed_tasks, dq_fail FROM ops.v_run_summary ORDER BY run_id DESC LIMIT 15")
    dq = q("SELECT stage, status, count(*) n FROM ops.dq_result GROUP BY 1,2")
    dq_pct = dq[dq.status == 'PASS'].n.sum() / max(dq.n.sum(), 1) * 100
    g, right = cols([1, 2])
    with g.container(border=True, key="card_gauge"):
        card_head("Kesehatan kualitas data", f"{num(dq.n.sum())} cek tercatat")
        gauge = go.Figure(go.Indicator(
            mode="gauge+number", value=dq_pct, number=dict(suffix="%", valueformat=".1f", font=dict(size=34, color=C["espresso"])),
            gauge=dict(axis=dict(range=[0, 100], visible=False), bar=dict(color=C["leaf"], thickness=.32),
                       bgcolor=C["crema"], borderwidth=0,
                       steps=[dict(range=[0, 90], color="#F6DED8"), dict(range=[90, 98], color="#F6E7D4"),
                              dict(range=[98, 100], color="#E6EEDC")])))
        style(gauge, 210, legend=False).update_layout(margin=dict(t=10, b=0, l=18, r=18))
        chart(gauge)
    with right:
        c1, c2, c3 = cols(3, "kpi")
        c1.metric("Run pipeline tercatat", num(len(q("SELECT run_id FROM ops.pipeline_run"))), border=True)
        c2.metric("Cek kualitas LULUS", f"{dq_pct:.1f}%".replace(".", ","), border=True)
        c3.metric("Baris di fact_sales", num(q("SELECT count(*) n FROM mart.hourly_store").shape[0] and q("SELECT SUM(transactions) n FROM mart.hourly_store").n[0]), border=True)
        with st.container(border=True, key="card_dqstage"):
            card_head("Hasil cek per tahap", "pre-load dan post-load")
            st.markdown("<div class='tbl-wrap'><table class='tbl'><tr><th>Tahap</th><th>Status</th><th style='text-align:right'>Jumlah cek</th></tr>"
                        + "".join(f"<tr><td>{html.escape(str(r.stage))}</td><td>{pill(r.status)}</td><td class='num'>{num(r.n)}</td></tr>"
                                  for r in dq.sort_values(['stage', 'status']).itertuples())
                        + "</table></div>", unsafe_allow_html=True)
    with st.container(border=True, key="card_runs"):
        card_head("Riwayat run pipeline", "sumber: ops.v_run_summary")
        rows = "".join(
            f"<tr><td>#{r.run_id}</td><td>{html.escape(str(r.trigger_type))}</td><td>{pill(r.status)}</td>"
            f"<td>{pd.to_datetime(r.started_at):%d-%m-%Y %H:%M}</td><td class='num'>{float(r.duration_s or 0):.1f} dtk</td>"
            f"<td class='num'>{num(r.rows_ingested or 0)}</td><td class='num'>{num(r.rows_loaded or 0)}</td>"
            f"<td class='num'>{int(r.failed_tasks or 0)}</td><td class='num'>{int(r.dq_fail or 0)}</td></tr>"
            for r in rs.itertuples())
        st.markdown("<div class='tbl-wrap'><table class='tbl'><tr><th>Run</th><th>Pemicu</th><th>Status</th><th>Mulai</th>"
                    "<th style='text-align:right'>Durasi</th><th style='text-align:right'>Baris masuk</th>"
                    "<th style='text-align:right'>Baris dimuat</th><th style='text-align:right'>Task gagal</th>"
                    "<th style='text-align:right'>Cek gagal</th></tr>" + rows + "</table></div>", unsafe_allow_html=True)
    dr = q("SELECT current_window, feature_name, psi, drift_status FROM ml.drift_report ORDER BY report_id")
    with st.container(border=True, key="card_drift"):
        card_head("Pemantauan drift data", "PSI < 0,10 stabil · 0,10–0,25 waspada · > 0,25 drift")
        st.markdown("<div class='tbl-wrap'><table class='tbl'><tr><th>Jendela</th><th>Fitur</th><th style='text-align:right'>PSI</th><th>Status</th></tr>"
                    + "".join(f"<tr><td>{html.escape(str(r.current_window))}</td><td>{html.escape(str(r.feature_name))}</td>"
                              f"<td class='num'>{f'{float(r.psi):.3f}'.replace('.', ',')}</td><td>{pill(r.drift_status)}</td></tr>"
                              for r in dr.itertuples())
                    + "</table></div>", unsafe_allow_html=True)

st.caption("Sumber: data POS harian tiga cabang Coffee Shop Marcapada (Banjarmasin, Banjarbaru, Kotabaru), "
           "1 Januari – 30 Juni 2023, diproses pipeline ke Data Warehouse.")
