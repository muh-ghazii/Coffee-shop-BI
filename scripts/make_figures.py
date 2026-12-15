"""Hitung angka insight dari DWH/ML dan buat gambar untuk laporan (reports/figures/*.png).

Semua angka dibaca dari skema mart/dw/ml/ops (hasil pipeline), bukan dari CSV mentah.
Hasil angka: reports/metrics/insights.json
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("MARCAPADA_HOME", str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from marcapada.db import read_sql  # noqa: E402

FIG = ROOT / "reports/figures"
MET = ROOT / "reports/metrics"
FIG.mkdir(parents=True, exist_ok=True)
# Palet cokelat (espresso–karamel–latte) mengikuti gaya laporan UAS 2
STORE_C = {"Marcapada Banjarmasin": "#5B3A1E", "Marcapada Banjarbaru": "#C0763A", "Marcapada Kotabaru": "#2F8C83"}
INK, INK2, GRID, ACCENT, MUTED = "#2b1d12", "#5e5045", "#ece4dc", "#7B4B2A", "#cfc3b8"
ACCENT2, LIGHT, HILITE = "#2F8C83", "#C9A27E", "#D2553A"
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
BROWN_CMAP = LinearSegmentedColormap.from_list("kopi", ["#FBF6F0", "#E8CFB2", "#C0895A", "#7B4B2A", "#3E2412"])
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": MUTED, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": .6, "axes.axisbelow": True,
                     "axes.titleweight": "bold", "axes.titlesize": 10, "axes.titlecolor": INK, "legend.frameon": False,
                     "savefig.dpi": 200, "savefig.bbox": "tight"})


def rp(x, pos=None):
    if abs(x) >= 1e9:
        return f"Rp{x/1e9:.1f} M".replace(".", ",")
    if abs(x) >= 1e6:
        return f"Rp{x/1e6:.0f} jt"
    return f"Rp{x:,.0f}".replace(",", ".")


def save(fig, name):
    fig.savefig(FIG / f"{name}.png", facecolor="white")
    plt.close(fig)


def q(sql):
    return read_sql(sql, role="admin")


def main():
    ins = {}
    daily = q("SELECT * FROM mart.sales_daily_store")
    daily["full_date"] = pd.to_datetime(daily.full_date)
    hourly = q("SELECT * FROM mart.hourly_store")
    hourly["full_date"] = pd.to_datetime(hourly.full_date)

    # ---- KPI
    tot = daily.revenue_idr.sum(); trx = daily.transactions.sum(); qty = daily.quantity.sum()
    m = daily.groupby("month_num").agg(rev=("revenue_idr", "sum"), trx=("transactions", "sum"), qty=("quantity", "sum"))
    m["ticket"] = m.rev / m.trx
    ins["kpi"] = {"pendapatan_idr": float(tot), "transaksi": int(trx), "unit": int(qty), "hari": int(daily.full_date.nunique()),
                  "rata2_pendapatan_harian": float(tot / daily.full_date.nunique()), "rata2_per_transaksi": float(tot / trx),
                  "pendapatan_bulanan": m.rev.round().astype(int).to_dict(), "transaksi_bulanan": m.trx.astype(int).to_dict(),
                  "ticket_bulanan": m.ticket.round().astype(int).to_dict(),
                  "pertumbuhan_jan_jun_pct": float((m.rev.iloc[-1] / m.rev.iloc[0] - 1) * 100),
                  "pertumbuhan_transaksi_pct": float((m.trx.iloc[-1] / m.trx.iloc[0] - 1) * 100),
                  "perubahan_ticket_pct": float((m.ticket.iloc[-1] / m.ticket.iloc[0] - 1) * 100)}
    st = daily.groupby("store_name").agg(rev=("revenue_idr", "sum"), trx=("transactions", "sum"))
    st["share"] = st.rev / st.rev.sum() * 100
    st["ticket"] = st.rev / st.trx
    ins["cabang"] = st.round(2).reset_index().to_dict(orient="records")

    # Gambar 1: pendapatan bulanan per cabang
    ms = daily.groupby(["month_num", "store_name"]).revenue_idr.sum().unstack()
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    w = .26
    names = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun"]
    for i, s in enumerate(STORE_C):
        ax.bar(np.arange(6) + (i - 1) * (w + .01), ms[s], w, color=STORE_C[s], label=s.replace("Marcapada ", ""))
    ax.set_xticks(range(6), names); ax.yaxis.set_major_formatter(rp)
    ax.set_title("Pendapatan bulanan per cabang (Rupiah)"); ax.legend(ncol=3, loc="upper left")
    save(fig, "f01_pendapatan_bulanan_cabang")

    # Gambar 2: transaksi vs rata-rata per transaksi (indeks Jan=100) -> satu sumbu
    fig, ax = plt.subplots(figsize=(7.2, 3.0))
    ax.plot(names, m.trx / m.trx.iloc[0] * 100, marker="o", lw=2, color=ACCENT, label="Jumlah transaksi")
    ax.plot(names, m.ticket / m.ticket.iloc[0] * 100, marker="s", lw=2, color=ACCENT2, label="Rata-rata nilai per transaksi")
    ax.plot(names, m.rev / m.rev.iloc[0] * 100, marker="^", lw=2, color=INK2, ls="--", label="Pendapatan")
    ax.set_ylabel("Indeks (Januari = 100)"); ax.legend(loc="upper left")
    ax.set_title("Pertumbuhan didorong jumlah transaksi, bukan nilai per transaksi")
    save(fig, "f02_indeks_pertumbuhan")

    # Gambar 3: heatmap jam x hari (transaksi rata-rata per cabang)
    hm = hourly.groupby(["day_of_week", "day_name_id", "hour_key"]).transactions.mean().unstack()
    fig, ax = plt.subplots(figsize=(7.2, 2.9))
    im = ax.imshow(hm.values, aspect="auto", cmap=BROWN_CMAP)
    ax.set_yticks(range(len(hm)), [i[1] for i in hm.index]); ax.set_xticks(range(hm.shape[1]), [f"{h:02d}" for h in hm.columns])
    ax.grid(False); ax.set_xlabel("Jam (WITA)")
    cb = fig.colorbar(im, ax=ax, pad=.01); cb.set_label("transaksi/jam per cabang")
    ax.set_title("Rata-rata transaksi per jam dan hari")
    save(fig, "f03_heatmap_jam_hari")
    hshare = hourly.groupby("hour_key").agg(trx=("transactions", "sum"), rev=("revenue_idr", "sum"))
    peak = hshare.loc[7:10]
    ins["jam"] = {"porsi_transaksi_07_10": float(peak.trx.sum() / hshare.trx.sum() * 100),
                  "porsi_pendapatan_07_10": float(peak.rev.sum() / hshare.rev.sum() * 100),
                  "jam_tersibuk": int(hshare.trx.idxmax()),
                  "trx_per_jam_puncak_rata2": float(hourly[hourly.hour_key.between(7, 10)].transactions.mean()),
                  "trx_per_jam_sore_15_19": float(hourly[hourly.hour_key.between(15, 19)].transactions.mean()),
                  "trx_jam_20": float(hourly[hourly.hour_key == 20].transactions.mean()),
                  "maks_trx_per_jam": int(hourly.transactions.max())}
    # Gambar 4: profil jam per cabang
    hp = hourly.groupby(["store_name", "hour_key"]).transactions.mean().unstack(0)
    fig, ax = plt.subplots(figsize=(7.2, 3.0))
    for s in STORE_C:
        ax.plot(hp.index, hp[s], marker="o", ms=3.5, lw=2, color=STORE_C[s], label=s.replace("Marcapada ", ""))
    ax.set_xlabel("Jam (WITA)"); ax.set_ylabel("Transaksi rata-rata"); ax.legend(ncol=3)
    ax.set_title("Profil transaksi per jam tiap cabang")
    save(fig, "f04_profil_jam_cabang")
    ins["jam_cabang_puncak"] = {s: int(hp[s].idxmax()) for s in STORE_C}

    # hari & efek kalender
    dow = daily.groupby(["day_of_week", "day_name_id"]).revenue_idr.mean()
    ins["hari"] = {k[1]: float(v) for k, v in dow.items()}
    ins["weekend_vs_weekday_pct"] = float((daily[daily.is_weekend].revenue_idr.mean() /
                                          daily[~daily.is_weekend].revenue_idr.mean() - 1) * 100)
    # efek kalender diukur relatif terhadap level 14 hari sekitarnya (menghilangkan tren)
    dd = daily.groupby("full_date").agg(rev=("revenue_idr", "sum"), hol=("is_holiday", "max"),
                                        cuti=("is_cuti_bersama", "max"), pay=("is_payday_window", "max"))
    dd["trend"] = dd.rev.rolling(15, center=True, min_periods=7).median()
    dd["rel"] = dd.rev / dd.trend - 1
    cal = q("SELECT full_date, is_ramadan FROM dw.dim_date"); cal["full_date"] = pd.to_datetime(cal.full_date)
    dd = dd.join(cal.set_index("full_date"))
    w = daily.groupby("full_date").agg(rain=("precipitation_mm", "mean"))
    dd = dd.join(w)
    eff = {
        "libur_nasional": float(dd[dd.hol].rel.mean() * 100), "n_libur": int(dd.hol.sum()),
        "cuti_bersama": float(dd[dd.cuti].rel.mean() * 100), "n_cuti": int(dd.cuti.sum()),
        "ramadan": float(dd[dd.is_ramadan].rel.mean() * 100), "bukan_ramadan": float(dd[~dd.is_ramadan].rel.mean() * 100),
        "periode_gajian": float(dd[dd.pay].rel.mean() * 100), "bukan_gajian": float(dd[~dd.pay].rel.mean() * 100),
        "hujan_ge_10mm": float(dd[dd.rain >= 10].rel.mean() * 100), "n_hujan": int((dd.rain >= 10).sum()),
        "kering_lt_1mm": float(dd[dd.rain < 1].rel.mean() * 100),
        "korelasi_hujan_vs_deviasi": float(dd[["rain", "rel"]].corr().iloc[0, 1]),
    }
    ins["efek_kalender_cuaca_pct_vs_tren"] = eff
    fig, ax = plt.subplots(figsize=(7.2, 2.8))
    labels = ["Libur nasional", "Cuti bersama", "Ramadan", "Periode gajian\n(tgl 25–2)", "Hari hujan\n(≥10 mm)"]
    vals = [eff["libur_nasional"], eff["cuti_bersama"], eff["ramadan"] - eff["bukan_ramadan"],
            eff["periode_gajian"] - eff["bukan_gajian"], eff["hujan_ge_10mm"] - eff["kering_lt_1mm"]]
    ax.bar(labels, vals, color=[ACCENT if abs(v) >= 3 else MUTED for v in vals], width=.55)
    ax.axhline(0, color=INK2, lw=.8)
    for i, v in enumerate(vals):
        ax.text(i, v + (0.3 if v >= 0 else -0.3), f"{v:+.1f}%".replace(".", ","), ha="center", va="bottom" if v >= 0 else "top", fontsize=8, color=INK)
    ax.set_ylim(min(vals) - 1.5, max(max(vals), 0) + 1.2)
    ax.set_ylabel("Selisih pendapatan vs tren (%)")
    ax.set_title("Pengaruh faktor kalender & cuaca Kalimantan Selatan terhadap pendapatan harian")
    save(fig, "f05_efek_kalender_cuaca")

    # kategori
    cat = q("SELECT p.product_category, p.product_group, SUM(f.revenue_idr) rev, SUM(f.quantity) qty FROM dw.fact_daily_product_sales f "
            "JOIN dw.dim_product p USING(product_key) GROUP BY 1,2 ORDER BY 3 DESC")
    cat["share"] = cat.rev / cat.rev.sum() * 100
    ins["kategori"] = cat.round(2).to_dict(orient="records")
    fig, ax = plt.subplots(figsize=(7.2, 3.0))
    c2 = cat.iloc[::-1]
    ax.barh(c2.product_category, c2.rev, color=ACCENT, height=.6)
    for y, (v, s) in enumerate(zip(c2.rev, c2.share)):
        ax.text(v, y, f"  {s:.1f}%".replace(".", ","), va="center", fontsize=8, color=INK)
    ax.xaxis.set_major_formatter(rp); ax.set_title("Pendapatan per kategori produk (Jan–Jun 2023)")
    save(fig, "f06_kategori")
    top = q("SELECT p.product_name, p.product_category, SUM(f.revenue_idr) rev FROM dw.fact_daily_product_sales f "
            "JOIN dw.dim_product p USING(product_key) GROUP BY 1,2 ORDER BY 3 DESC LIMIT 10")
    ins["top10_produk"] = top.to_dict(orient="records")
    pv = q("SELECT count(DISTINCT product_key) n, SUM(CASE WHEN NOT is_standard_price THEN transactions END) trx_nonstd, "
           "SUM(transactions) trx FROM dw.product_price_variant")
    ins["varian_harga"] = pv.iloc[0].to_dict()

    # ---- ML: perbandingan model
    comp = pd.read_csv(MET / "forecast_comparison.csv")
    ins["forecast"] = comp.round(4).to_dict(orient="records")
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    c3 = comp.sort_values("test_WAPE", ascending=False)
    lbl = {"B1_seasonal_naive": "B1 Seasonal naive", "B2_mean_4_minggu": "B2 Rata-rata 4 minggu", "M1_ridge": "M1 Ridge",
           "M2_random_forest": "M2 Random Forest", "M3_xgboost": "M3 XGBoost", "M4_xgboost_eksternal": "M4 XGBoost + eksternal",
           "M5_xgboost_rasio": "M5 XGBoost rasio-level", "M6_xgboost_rasio_eksternal": "M6 XGBoost rasio + eksternal"}
    y = np.arange(len(c3))
    ax.barh(y + .18, c3.cv_WAPE, .34, color=MUTED, label="CV (4 lipatan × 14 hari)")
    ax.barh(y - .18, c3.test_WAPE, .34, color=[HILITE if s else LIGHT for s in c3.selected], label="Hold-out 28 hari")
    for yy, v in zip(y, c3.test_WAPE):
        ax.text(v, yy - .18, f" {v:.1f}%".replace(".", ","), va="center", fontsize=7.5, color=INK)
    ax.set_yticks(y, [lbl[n] for n in c3.model]); ax.set_xlabel("WAPE per cabang per jam (%) — lebih kecil lebih baik")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.17), ncol=2); ax.set_xlim(0, c3.cv_WAPE.max() * 1.12)
    ax.set_title("Baseline → model → perbandingan (prakiraan unit per jam)")
    save(fig, "f07_perbandingan_model")
    # actual vs prediksi harian per cabang (hold-out, model terpilih) + future
    fv = q("SELECT forecast_type, forecast_date, store_name, SUM(actual_qty) a, SUM(predicted_qty) p FROM mart.forecast_vs_actual GROUP BY 1,2,3")
    fv["forecast_date"] = pd.to_datetime(fv.forecast_date)
    b1 = q("SELECT f.forecast_date, s.store_name, SUM(f.predicted_qty) p FROM ml.forecast_hourly f JOIN ml.model_registry r USING(model_id) "
           "JOIN dw.dim_store s USING(store_key) WHERE r.model_name='B1_seasonal_naive' GROUP BY 1,2")
    b1["forecast_date"] = pd.to_datetime(b1.forecast_date)
    fig, axs = plt.subplots(3, 1, figsize=(7.2, 6.4), sharex=True)
    for ax, s in zip(axs, STORE_C):
        bt = fv[(fv.store_name == s) & (fv.forecast_type == "backtest")].sort_values("forecast_date")
        fu = fv[(fv.store_name == s) & (fv.forecast_type == "future")].sort_values("forecast_date")
        bb = b1[b1.store_name == s].sort_values("forecast_date")
        ax.plot(bt.forecast_date, bt.a, color=INK, lw=2, marker="o", ms=3, label="Aktual")
        ax.plot(bt.forecast_date, bt.p, color=STORE_C[s], lw=2, label="Prediksi model terpilih")
        ax.plot(bb.forecast_date, bb.p, color=MUTED, lw=1.5, ls=":", label="Baseline B1")
        ax.plot(fu.forecast_date, fu.p, color=STORE_C[s], lw=2, ls="--", marker="s", ms=3, label="Prakiraan 1–7 Juli")
        ax.set_title(s, loc="left", fontsize=9); ax.set_ylabel("unit/hari")
    import matplotlib.dates as mdates
    axs[-1].xaxis.set_major_locator(mdates.DayLocator(interval=4))
    axs[-1].xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
    axs[0].legend(ncol=4, fontsize=7.5, loc="upper left", bbox_to_anchor=(0, 1.35))
    fig.suptitle("Aktual vs prediksi unit terjual harian (hold-out 3–30 Juni 2023)", y=1.02, fontweight="bold", fontsize=10)
    save(fig, "f08_aktual_vs_prediksi")
    # per jam satu hari contoh
    hb = q("SELECT f.forecast_date, f.hour_key, s.store_name, f.actual_qty a, f.predicted_qty p FROM ml.forecast_hourly f "
           "JOIN ml.model_registry r USING(model_id) JOIN dw.dim_store s USING(store_key) WHERE r.is_selected AND f.forecast_type='backtest'")
    hb["err"] = (hb.p - hb.a).abs()
    byh = hb.groupby("hour_key").apply(lambda g: g.err.sum() / g.a.sum() * 100)
    ins["wape_per_jam"] = byh.round(2).to_dict()
    lam = hb.p.clip(lower=0.5)
    ins["batas_bawah_wape_poisson_pct"] = float((np.sqrt(2 * lam / np.pi)).sum() / hb.a.sum() * 100)
    # feature importance
    fi = pd.read_csv(MET / "feature_importance.csv").head(12).iloc[::-1]
    fig, ax = plt.subplots(figsize=(7.2, 3.3))
    ax.barh(fi.feature_name, fi.importance, color=ACCENT, height=.6)
    ax.set_xlabel("Importance (gain ternormalisasi)"); ax.set_title("12 fitur terpenting model terpilih")
    save(fig, "f09_feature_importance")
    # drift
    dr = pd.read_csv(MET / "data_drift.csv")
    md = pd.read_csv(MET / "model_drift_weekly.csv")
    ins["drift"] = dr.round(4).to_dict(orient="records"); ins["model_drift"] = md.round(3).to_dict(orient="records")
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0), gridspec_kw={"width_ratios": [1.4, 1]})
    d1 = dr[dr.reference_window.str.startswith("latih")]
    axs[0].barh(d1.feature_name, d1.psi.clip(upper=2), color=[ACCENT if p > .25 else MUTED for p in d1.psi], height=.6)
    axs[0].axvline(.1, color=INK2, ls=":", lw=1); axs[0].axvline(.25, color=INK2, ls="--", lw=1)
    for yy, p in enumerate(d1.psi):
        axs[0].text(min(p, 2), yy, f" {p:.2f}".replace(".", ","), va="center", fontsize=7.5)
    axs[0].set_xlabel("PSI (dipotong di 2)"); axs[0].set_title("Data drift: latih vs hold-out", fontsize=9)
    axs[1].plot(md["mulai"].str[5:], md.WAPE, marker="o", color=ACCENT, lw=2, label="WAPE mingguan")
    axs[1].axhline(md.cv_WAPE.iloc[0], color=INK2, ls="--", lw=1, label="WAPE CV")
    axs[1].set_ylim(0, max(md.WAPE.max(), md.cv_WAPE.iloc[0]) * 1.3); axs[1].legend(fontsize=7.5, loc="lower right")
    axs[1].set_title("Model drift: WAPE per minggu", fontsize=9); axs[1].tick_params(axis="x", labelsize=7)
    save(fig, "f10_drift")
    # cluster
    ce = pd.read_csv(MET / "cluster_evaluation.csv"); cs = pd.read_csv(MET / "cluster_summary.csv")
    pc = pd.read_csv(MET / "product_clusters.csv")
    ins["cluster_eval"] = ce.round(4).to_dict(orient="records"); ins["cluster_summary"] = cs.round(4).to_dict(orient="records")
    ins["growth_ratio_stats"] = pc.growth_ratio.describe().round(3).to_dict()
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0))
    km = ce[ce.algorithm == "kmeans"]; ag = ce[ce.algorithm != "kmeans"]
    axs[0].plot(km.k, km.silhouette, marker="o", color=ACCENT2, lw=2, label="K-Means")
    axs[0].plot(ag.k, ag.silhouette, marker="s", color=HILITE, lw=2, ls="--", label="Agglomerative (Ward)")
    axs[0].set_xlabel("k"); axs[0].set_ylabel("Silhouette"); axs[0].legend(fontsize=7.5); axs[0].set_title("Silhouette vs k", fontsize=9)
    axs[1].plot(km.k, km.inertia, marker="o", color=INK2, lw=2); axs[1].set_xlabel("k"); axs[1].set_ylabel("Inertia")
    axs[1].set_title("Elbow (inertia K-Means)", fontsize=9)
    save(fig, "f11_evaluasi_cluster")
    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    cols = ["#5B3A1E", "#C0763A", "#2F8C83"]
    for i, (cid, g) in enumerate(pc.groupby("cluster_id")):
        ax.scatter(g.quantity, g.avg_price_idr, s=np.sqrt(g.revenue_idr) / 60, color=cols[i % 3], alpha=.85,
                   edgecolor="white", lw=1, label=g.cluster_label.iloc[0])
    ax.set_xscale("log"); ax.set_yscale("log"); ax.set_xlabel("Unit terjual (log)"); ax.set_ylabel("Harga rata-rata Rp (log)")
    ax.legend(fontsize=7, loc="upper right"); ax.set_title("Segmentasi 80 produk (K-Means, ukuran = pendapatan)")
    save(fig, "f12_scatter_cluster")
    # ---- benchmark
    bs = pd.read_csv(MET / "benchmark_scale.csv"); bq = pd.read_csv(MET / "benchmark_query.csv")
    ins["benchmark"] = bs.to_dict(orient="records"); ins["query"] = bq.to_dict(orient="records")
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0))
    real = bs[bs.label.str.startswith("nyata")]; syn = bs[~bs.label.str.startswith("nyata")]
    axs[0].plot(real.rows / 1e3, real.total_s, marker="o", color=ACCENT, lw=2, label="Data nyata (10–100%)")
    axs[0].plot(syn.rows / 1e3, syn.total_s, marker="s", color=HILITE, lw=2, ls="--", label="Uji beban SINTETIS ×2, ×4")
    axs[0].set_xlabel("Ribu baris"); axs[0].set_ylabel("Durasi ETL (dtk)"); axs[0].legend(fontsize=7.5)
    axs[0].set_title("Durasi pipeline vs volume", fontsize=9)
    stg = ["extract_pos", "profile_raw", "transform_silver", "load_staging", "load_facts", "dq_post_load"]
    bottom = np.zeros(len(bs))
    shades = ["#EAD7C3", "#D2AE88", "#A87444", "#C9A27E", "#5B3A1E", "#8a7a6c"]
    for s_, c_ in zip(stg, shades):
        axs[1].bar(range(len(bs)), bs[s_], bottom=bottom, color=c_, label=s_, width=.6, edgecolor="white", lw=1)
        bottom += bs[s_].values
    axs[1].set_xticks(range(len(bs)), [l.replace("nyata_", "").replace("SINTETIS_", "S ") for l in bs.label], fontsize=7.5)
    axs[1].set_ylabel("dtk"); axs[1].legend(fontsize=6.5, loc="upper left"); axs[1].set_title("Durasi per tahap", fontsize=9)
    save(fig, "f13_skalabilitas")
    # staffing
    sp = q("SELECT s.store_name, p.hour_key, MAX(p.recommended_barista) b, AVG(p.predicted_qty) qty FROM ml.staffing_plan p "
           "JOIN dw.dim_store s USING(store_key) GROUP BY 1,2")
    ins["staffing"] = sp.round(2).to_dict(orient="records")
    # data quality
    dq = q("SELECT stage, dimension, status, count(*) n FROM ops.dq_result GROUP BY 1,2,3")
    ins["dq"] = dq.to_dict(orient="records")
    (MET / "insights.json").write_text(json.dumps(ins, indent=1, ensure_ascii=False, default=float))
    print(json.dumps({k: ins[k] for k in ("kpi", "jam", "weekend_vs_weekday_pct", "efek_kalender_cuaca_pct_vs_tren",
                                         "varian_harga", "batas_bawah_wape_poisson_pct", "jam_cabang_puncak")},
                     indent=1, ensure_ascii=False, default=float))


if __name__ == "__main__":
    main()
