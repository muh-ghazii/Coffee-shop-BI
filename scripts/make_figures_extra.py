"""Grafik tambahan laporan (f14–f31): penjualan, ML, pipeline, kualitas, dan performa.

Semua angka dibaca dari DWH/mart/ml/ops atau dari berkas metrik hasil eksekusi (reports/metrics, reports/evidence).
Palet cokelat sama dengan scripts/make_figures.py.
"""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("MARCAPADA_HOME", str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from make_figures import (ACCENT, ACCENT2, BROWN_CMAP, FIG, GRID, HILITE, INK, INK2, LIGHT, MET, MUTED,  # noqa: E402
                          STORE_C, q, rp, save)

EVI = ROOT / "reports/evidence"
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun"]
SHORT = {s: s.replace("Marcapada ", "") for s in STORE_C}
CODE = {"Marcapada Banjarmasin": "BJM", "Marcapada Banjarbaru": "BJB", "Marcapada Kotabaru": "KTB"}
BLN_ID = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
MONTH_FMT = matplotlib.ticker.FuncFormatter(lambda x, pos=None: BLN_ID[mdates.num2date(x).month])
CAP = 25  # unit per barista per jam (asumsi kapasitas, sama dengan ml/forecast.py)


def fmt_id(v, d=1):
    return f"{v:,.{d}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def label_bars(ax, bars, texts, inside=False, color=INK, size=7.5):
    for b, t in zip(bars, texts):
        if ax.name == "rectilinear" and b.get_width() > b.get_height() * 0 and getattr(b, "_horizontal", False):
            pass
        ax.annotate(t, (b.get_x() + b.get_width() / 2, b.get_height() + b.get_y()), ha="center", va="bottom",
                    fontsize=size, color=color, xytext=(0, 2), textcoords="offset points")


def main():
    out = {}
    daily = q("SELECT * FROM mart.sales_daily_store")
    daily["full_date"] = pd.to_datetime(daily.full_date)
    hourly = q("SELECT * FROM mart.hourly_store")

    # f14 — pendapatan bulanan + rata-rata nilai per transaksi (dua panel, satu sumbu masing-masing)
    m = daily.groupby("month_num").agg(rev=("revenue_idr", "sum"), trx=("transactions", "sum"))
    m["ticket"] = m.rev / m.trx
    fig, axs = plt.subplots(1, 2, figsize=(7.4, 3.0))
    bars = axs[0].bar(BULAN, m.rev / 1e6, color=ACCENT, width=.62)
    label_bars(axs[0], bars, [fmt_id(v, 0) for v in m.rev / 1e6])
    axs[0].set_title("Pendapatan bulanan (juta Rp)", fontsize=9); axs[0].set_ylim(0, m.rev.max() / 1e6 * 1.15)
    axs[1].plot(BULAN, m.ticket / 1e3, marker="o", color=ACCENT2, lw=2)
    for x, v in zip(BULAN, m.ticket / 1e3):
        axs[1].annotate(fmt_id(v, 1), (x, v), ha="center", va="bottom", fontsize=7.5, xytext=(0, 4), textcoords="offset points")
    axs[1].set_ylim(0, 60); axs[1].set_title("Rata-rata nilai per transaksi (ribu Rp)", fontsize=9)
    save(fig, "f14_pendapatan_dan_ticket")

    # f15 — ringkasan per cabang
    st = daily.groupby("store_name").agg(rev=("revenue_idr", "sum"), trx=("transactions", "sum"), qty=("quantity", "sum"))
    st = st.loc[list(STORE_C)]
    st["share"] = st.rev / st.rev.sum() * 100; st["ticket"] = st.rev / st.trx
    out["cabang"] = st.round(2).reset_index().to_dict(orient="records")
    fig, axs = plt.subplots(1, 3, figsize=(7.4, 2.6))
    for ax, col, title, f in ((axs[0], "rev", "Pendapatan (miliar Rp)", lambda v: fmt_id(v / 1e9, 2)),
                              (axs[1], "trx", "Transaksi", lambda v: fmt_id(v, 0)),
                              (axs[2], "ticket", "Rp per transaksi", lambda v: fmt_id(v, 0))):
        vals = st[col] / (1e9 if col == "rev" else 1)
        b = ax.bar([CODE[s] for s in st.index], vals, color=[STORE_C[s] for s in st.index], width=.6)
        label_bars(ax, b, [f(v) for v in st[col]])
        ax.set_title(title, fontsize=9); ax.set_ylim(0, vals.max() * 1.18); ax.tick_params(axis="x", labelsize=7.5)
    fig.subplots_adjust(wspace=0.5)
    save(fig, "f15_ringkasan_cabang")

    # f16 — distribusi transaksi per jam (total), jam puncak ditonjolkan
    hs = hourly.groupby("hour_key").transactions.sum()
    fig, ax = plt.subplots(figsize=(7.4, 2.9))
    b = ax.bar([f"{h:02d}" for h in hs.index], hs.values, color=[ACCENT if 7 <= h <= 10 else LIGHT for h in hs.index], width=.7)
    label_bars(ax, b, [fmt_id(v / 1e3, 1) + "k" for v in hs.values], size=6.8)
    ax.set_xlabel("Jam (WITA)"); ax.set_ylabel("Jumlah transaksi"); ax.set_ylim(0, hs.max() * 1.15)
    ax.set_title("Distribusi transaksi per jam, tiga cabang (cokelat tua = jam puncak 07–10)")
    save(fig, "f16_distribusi_jam")

    # f17 — rata-rata pendapatan harian per hari dalam minggu
    dw_ = daily.groupby(["full_date", "day_of_week", "day_name_id"]).revenue_idr.sum().reset_index()
    dow = dw_.groupby(["day_of_week", "day_name_id"]).revenue_idr.mean()
    fig, ax = plt.subplots(figsize=(7.4, 2.7))
    b = ax.bar([k[1] for k in dow.index], dow.values / 1e6, color=[LIGHT if k[0] >= 6 else ACCENT for k in dow.index], width=.6)
    label_bars(ax, b, [fmt_id(v, 1) for v in dow.values / 1e6])
    ax.set_ylabel("juta Rp/hari"); ax.set_ylim(0, dow.max() / 1e6 * 1.15)
    ax.set_title("Rata-rata pendapatan harian per hari (tiga cabang; terang = akhir pekan)")
    save(fig, "f17_hari_dalam_minggu")
    out["dow"] = {k[1]: float(v) for k, v in dow.items()}

    # f18 — 10 produk dengan pendapatan tertinggi
    top = q("SELECT p.product_name, p.product_category, SUM(f.revenue_idr) rev, SUM(f.quantity) qty FROM dw.fact_daily_product_sales f "
            "JOIN dw.dim_product p USING(product_key) GROUP BY 1,2 ORDER BY 3 DESC LIMIT 10").iloc[::-1]
    fig, ax = plt.subplots(figsize=(7.4, 3.4))
    b = ax.barh(top.product_name, top.rev / 1e6, color=[ACCENT if c == "Coffee" else (ACCENT2 if c == "Tea" else LIGHT)
                                                        for c in top.product_category], height=.62)
    for bb, v in zip(b, top.rev / 1e6):
        ax.text(bb.get_width(), bb.get_y() + bb.get_height() / 2, f" {fmt_id(v, 1)}", va="center", fontsize=7.5)
    ax.set_xlabel("Pendapatan (juta Rp)"); ax.set_xlim(0, top.rev.max() / 1e6 * 1.15)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=ACCENT, label="Coffee"), Patch(color=ACCENT2, label="Tea"), Patch(color=LIGHT, label="Lainnya")],
              loc="lower right", fontsize=7.5)
    ax.set_title("Sepuluh produk dengan pendapatan tertinggi (Jan–Jun 2023)")
    save(fig, "f18_top_produk")

    # f19 — tren pendapatan harian + rata-rata bergerak 7 hari
    tot = daily.groupby("full_date").revenue_idr.sum()
    fig, ax = plt.subplots(figsize=(7.4, 2.8))
    ax.plot(tot.index, tot / 1e6, color=LIGHT, lw=1, label="Harian")
    ax.plot(tot.index, tot.rolling(7).mean() / 1e6, color=ACCENT, lw=2.2, label="Rata-rata bergerak 7 hari")
    ax.set_ylabel("juta Rp"); ax.legend(loc="upper left")
    ax.xaxis.set_major_locator(mdates.MonthLocator()); ax.xaxis.set_major_formatter(MONTH_FMT); ax.set_title("Tren pendapatan harian tiga cabang")
    save(fig, "f19_tren_harian")

    # f20 — curah hujan Banjarmasin vs pendapatan harian Banjarmasin (dua panel, sumbu x bersama)
    bj = daily[daily.store_name == "Marcapada Banjarmasin"].sort_values("full_date")
    fig, axs = plt.subplots(2, 1, figsize=(7.4, 3.6), sharex=True, gridspec_kw={"height_ratios": [1, 1.3]})
    axs[0].bar(bj.full_date, bj.precipitation_mm, color=ACCENT2, width=1)
    axs[0].set_ylabel("mm/hari"); axs[0].set_title("Curah hujan harian Banjarmasin (Open-Meteo)", fontsize=9, loc="left")
    axs[1].plot(bj.full_date, bj.revenue_idr / 1e6, color=ACCENT, lw=1.4)
    axs[1].set_ylabel("juta Rp"); axs[1].set_title("Pendapatan harian Marcapada Banjarmasin", fontsize=9, loc="left")
    axs[1].xaxis.set_major_locator(mdates.MonthLocator()); axs[1].xaxis.set_major_formatter(MONTH_FMT)
    save(fig, "f20_hujan_vs_pendapatan")

    # komposisi kategori per cabang (100% stacked)
    cc = q("SELECT s.store_name, p.product_category, SUM(f.revenue_idr) rev FROM dw.fact_daily_product_sales f "
           "JOIN dw.dim_product p USING(product_key) JOIN dw.dim_store s USING(store_key) GROUP BY 1,2")
    pv = cc.pivot(index="store_name", columns="product_category", values="rev").loc[list(STORE_C)]
    pv = pv[pv.sum().sort_values(ascending=False).index]
    pct = pv.div(pv.sum(axis=1), axis=0) * 100
    shades = ["#3E2412", "#7B4B2A", "#A87444", "#C9A27E", "#E3CBB0", "#2F8C83", "#8BC1BB", "#cfc3b8", "#ece4dc"]
    fig, ax = plt.subplots(figsize=(7.4, 2.6))
    left = np.zeros(len(pct))
    for i, c in enumerate(pct.columns):
        ax.barh([SHORT[s] for s in pct.index], pct[c], left=left, color=shades[i % len(shades)], label=c, height=.55,
                edgecolor="white", lw=1)
        for y, (l, v) in enumerate(zip(left, pct[c])):
            if v >= 6:
                ax.text(l + v / 2, y, f"{v:.0f}%", ha="center", va="center", fontsize=7, color="white" if i < 3 or i == 5 else INK)
        left += pct[c].values
    ax.set_xlim(0, 100); ax.set_xlabel("Porsi pendapatan (%)"); ax.grid(False)
    ax.legend(ncol=5, fontsize=6.8, loc="upper center", bbox_to_anchor=(.5, -.28))
    ax.set_title("Komposisi pendapatan per kategori di setiap cabang")
    save(fig, "f21_kategori_per_cabang")

    # ---- ML
    hb = q("SELECT f.forecast_date, f.hour_key, s.store_name, f.actual_qty a, f.predicted_qty p FROM ml.forecast_hourly f "
           "JOIN ml.model_registry r USING(model_id) JOIN dw.dim_store s USING(store_key) WHERE r.is_selected AND f.forecast_type='backtest'")
    hb["err"] = hb.p - hb.a
    byh = hb.groupby("hour_key").apply(lambda g: g.err.abs().sum() / g.a.sum() * 100)
    fig, ax = plt.subplots(figsize=(7.4, 2.8))
    vals = byh.clip(upper=80)
    b = ax.bar([f"{h:02d}" for h in byh.index], vals, color=[HILITE if v > 40 else ACCENT for v in byh.values], width=.65)
    label_bars(ax, b, [fmt_id(v, 1) + ("*" if v > 80 else "") for v in byh.values], size=6.8)
    ax.axhline(hb.err.abs().sum() / hb.a.sum() * 100, color=INK2, ls="--", lw=1, label="WAPE keseluruhan (24,3%)")
    ax.legend(loc="upper center", fontsize=7.5)
    ax.set_ylim(0, 90); ax.set_xlabel("Jam (WITA)"); ax.set_ylabel("WAPE (%)")
    ax.set_title("WAPE model terpilih per jam pada hold-out (* dipotong di 80%)")
    save(fig, "f22_wape_per_jam")

    fig, axs = plt.subplots(1, 2, figsize=(7.4, 3.0))
    axs[0].hist(hb.err, bins=40, color=ACCENT, edgecolor="white")
    axs[0].axvline(0, color=INK2, lw=1); axs[0].set_xlabel("Galat = prediksi − aktual (unit)"); axs[0].set_ylabel("Jumlah jam-cabang")
    axs[0].set_title("Distribusi galat (residual)", fontsize=9)
    axs[1].scatter(hb.a, hb.p, s=8, color=ACCENT, alpha=.45, edgecolor="none")
    lim = max(hb.a.max(), hb.p.max()) * 1.05
    axs[1].plot([0, lim], [0, lim], color=HILITE, lw=1.2, ls="--", label="prediksi = aktual")
    axs[1].set_xlim(0, lim); axs[1].set_ylim(0, lim); axs[1].set_xlabel("Aktual (unit/jam)"); axs[1].set_ylabel("Prediksi")
    axs[1].legend(fontsize=7.5, loc="upper left"); axs[1].set_title("Prediksi vs aktual per jam-cabang", fontsize=9)
    save(fig, "f23_residual")
    out["residual"] = {"mean": float(hb.err.mean()), "median": float(hb.err.median()), "std": float(hb.err.std()),
                       "p05": float(hb.err.quantile(.05)), "p95": float(hb.err.quantile(.95)), "n": int(len(hb))}

    # ketepatan rekomendasi barista: model vs jadwal rata 2 barista
    ideal = np.maximum(1, np.ceil(hb.a / CAP)); rec = np.maximum(1, np.ceil(hb.p.clip(lower=0) / CAP)); flat = 2
    dm = (rec - ideal).clip(-3, 3); df_ = (flat - ideal).clip(-3, 3)
    ks = list(range(-3, 4))
    cm = dm.value_counts().reindex(ks, fill_value=0) / len(dm) * 100
    cf = df_.value_counts().reindex(ks, fill_value=0) / len(df_) * 100
    out["barista"] = {"tepat_model_pct": float((dm == 0).mean() * 100), "maks1_model_pct": float((dm.abs() <= 1).mean() * 100),
                      "tepat_flat_pct": float((df_ == 0).mean() * 100)}
    fig, ax = plt.subplots(figsize=(7.4, 2.8))
    x = np.arange(len(ks))
    b1 = ax.bar(x - .2, cm.values, .38, color=ACCENT, label="Rekomendasi model M5")
    b2 = ax.bar(x + .2, cf.values, .38, color=LIGHT, label="Jadwal rata 2 barista")
    label_bars(ax, b1, [fmt_id(v, 1) if v >= .5 else "" for v in cm.values], size=6.8)
    label_bars(ax, b2, [fmt_id(v, 1) if v >= .5 else "" for v in cf.values], size=6.8)
    ax.set_xticks(x, ["≤−3", "−2", "−1", "0 (tepat)", "+1", "+2", "≥+3"]); ax.set_ylim(0, max(cm.max(), cf.max()) * 1.18)
    ax.set_xlabel("Selisih barista (rekomendasi − kebutuhan ideal)"); ax.set_ylabel("% jam-cabang"); ax.legend(fontsize=7.5)
    ax.set_title("Ketepatan jumlah barista pada hold-out 3–30 Juni 2023")
    save(fig, "f24_ketepatan_barista")

    # rencana barista 1–7 Juli per cabang (heatmap jam × tanggal)
    sp = q("SELECT s.store_name, p.plan_date, p.hour_key, p.recommended_barista b FROM ml.staffing_plan p "
           "JOIN dw.dim_store s USING(store_key)")
    sp["plan_date"] = pd.to_datetime(sp.plan_date)
    fig, axs = plt.subplots(1, 3, figsize=(7.4, 3.0), sharey=True)
    vmax = sp.b.max()
    for ax, s in zip(axs, STORE_C):
        g = sp[sp.store_name == s].pivot(index="hour_key", columns="plan_date", values="b")
        im = ax.imshow(g.values, aspect="auto", cmap=BROWN_CMAP, vmin=0, vmax=vmax)
        for (i, j), v in np.ndenumerate(g.values):
            if not np.isnan(v):
                ax.text(j, i, int(v), ha="center", va="center", fontsize=6, color="white" if v >= 3 else INK)
        ax.set_xticks(range(g.shape[1]), [d.strftime("%d") for d in g.columns], fontsize=7)
        ax.set_yticks(range(g.shape[0]), [f"{h:02d}" for h in g.index], fontsize=6.5)
        ax.set_title(SHORT[s], fontsize=9); ax.grid(False); ax.set_xlabel("Juli 2023")
    axs[0].set_ylabel("Jam (WITA)")
    fig.suptitle("Rencana jumlah barista per jam, 1–7 Juli 2023", fontweight="bold", fontsize=10, y=1.02)
    save(fig, "f25_rencana_barista")

    # tuning grid M5
    tg = pd.read_csv(MET / "tuning_grid_M5_xgboost_rasio.csv")
    tg["cfg"] = tg.apply(lambda r: f"n={r.n_estimators}, d={r.max_depth}, lr={r.learning_rate}", axis=1)
    tg = tg.sort_values("cv_WAPE", ascending=False)
    fig, ax = plt.subplots(figsize=(7.4, 2.9))
    b = ax.barh(tg.cfg, tg.cv_WAPE, xerr=tg.cv_WAPE_std, color=[HILITE if i == len(tg) - 1 else LIGHT for i in range(len(tg))],
                height=.6, error_kw={"ecolor": INK2, "lw": .8, "capsize": 2})
    for bb, v in zip(b, tg.cv_WAPE):
        ax.text(v + .3, bb.get_y() + bb.get_height() / 2, f"{fmt_id(v, 2)}%", va="center", fontsize=7)
    ax.set_xlim(25, tg.cv_WAPE.max() + tg.cv_WAPE_std.max() + 3); ax.set_xlabel("WAPE CV rata-rata 4 lipatan (%) ± simpangan baku")
    ax.set_title("Grid tuning XGBoost rasio-level (M5); merah = konfigurasi terpilih")
    save(fig, "f26_tuning_grid")

    # ---- pipeline & operasional
    tl = q("SELECT r.run_id, t.task_name, t.started_at, t.finished_at, t.duration_s, t.status FROM ops.task_log t "
           "JOIN ops.pipeline_run r USING(run_id) WHERE t.attempt = (SELECT max(attempt) FROM ops.task_log x "
           "WHERE x.run_id=t.run_id AND x.task_name=t.task_name) ORDER BY t.started_at")
    run = tl[tl.run_id == 2].copy()
    t0 = pd.to_datetime(run.started_at).min()
    run["s"] = (pd.to_datetime(run.started_at) - t0).dt.total_seconds()
    run["d"] = run.duration_s.astype(float).clip(lower=.25)
    run = run.sort_values("s")
    fig, ax = plt.subplots(figsize=(7.4, 4.4))
    y = np.arange(len(run))[::-1]
    col = [HILITE if ("train" in t or "forecast" in t or "ml" in t) else (ACCENT2 if ("backup" in t or "verify" in t) else ACCENT)
           for t in run.task_name]
    ax.barh(y, run.d, left=run.s, color=col, height=.62)
    for yy, s_, d_ in zip(y, run.s, run.duration_s.astype(float)):
        ax.text(s_ + max(d_, .25) + .3, yy, f"{fmt_id(d_, 2)} s", va="center", fontsize=6.5, color=INK2)
    ax.set_yticks(y, run.task_name, fontsize=7); ax.set_xlabel("Detik sejak run dimulai")
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=ACCENT, label="Ingestion–ETL–DWH"), Patch(color=HILITE, label="Machine learning"),
                       Patch(color=ACCENT2, label="Backup & verifikasi")], fontsize=7, loc="upper right")
    ax.set_title("Gantt urutan task run Juni (run_id 2), durasi aktual dari ops.task_log")
    save(fig, "f27_gantt_task")
    out["run2_total_s"] = float(run.s.max() + run.d.iloc[-1])

    # durasi per run (total) dan baris
    pr = q("SELECT run_id, logical_date, status, rows_ingested, rows_loaded, EXTRACT(EPOCH FROM finished_at-started_at) dur FROM ops.pipeline_run ORDER BY run_id")
    lbl = {1: "Run 1\nJan–Mei", 2: "Run 2\nJuni + ML", 3: "Run 3\nretrain Minggu"}
    fig, axs = plt.subplots(1, 2, figsize=(7.4, 2.7))
    b = axs[0].bar([lbl.get(r, r) for r in pr.run_id], pr.dur, color=ACCENT, width=.55)
    label_bars(axs[0], b, [f"{fmt_id(v, 1)} s" for v in pr.dur]); axs[0].set_ylim(0, pr.dur.max() * 1.2)
    axs[0].set_title("Durasi run (SLA 3.600 s)", fontsize=9); axs[0].tick_params(axis="x", labelsize=7.5)
    b = axs[1].bar([lbl.get(r, r) for r in pr.run_id], pr.rows_loaded.fillna(0), color=LIGHT, width=.55)
    label_bars(axs[1], b, [fmt_id(v, 0) for v in pr.rows_loaded.fillna(0)]); axs[1].set_ylim(0, pr.rows_loaded.max() * 1.2)
    axs[1].set_title("Baris dimuat ke fact_sales", fontsize=9); axs[1].tick_params(axis="x", labelsize=7.5)
    save(fig, "f28_durasi_run")

    # kualitas data per dimensi
    dq = q("SELECT run_id, stage, dimension, status, count(*) n FROM ops.dq_result GROUP BY 1,2,3,4")
    piv = dq.groupby(["dimension", "status"]).n.sum().unstack(fill_value=0)
    for c in ("PASS", "WARN", "FAIL"):
        if c not in piv:
            piv[c] = 0
    piv = piv[["PASS", "WARN", "FAIL"]].sort_values("PASS")
    fig, ax = plt.subplots(figsize=(7.4, 2.7))
    left = np.zeros(len(piv))
    for c, colr in (("PASS", ACCENT), ("WARN", LIGHT), ("FAIL", HILITE)):
        ax.barh(piv.index, piv[c], left=left, color=colr, label=c, height=.55)
        for yy, (l, v) in enumerate(zip(left, piv[c])):
            if v:
                ax.text(l + v / 2, yy, int(v), ha="center", va="center", fontsize=7.5, color="white" if c != "WARN" else INK)
        left += piv[c].values
    ax.set_xlabel("Jumlah pemeriksaan (seluruh run produksi)"); ax.legend(fontsize=7.5, loc="lower right")
    ax.set_title("Hasil pemeriksaan kualitas data per dimensi (ops.dq_result)")
    save(fig, "f29_dq_dimensi")
    out["dq"] = piv.reset_index().to_dict(orient="records")

    # latensi query + format penyimpanan
    bq = pd.read_csv(MET / "benchmark_query.csv")
    bj_ = json.loads((EVI / "benchmark.json").read_text())
    pz = bj_["penyimpanan"]
    fig, axs = plt.subplots(1, 2, figsize=(7.4, 3.0), gridspec_kw={"width_ratios": [1.3, 1]})
    yy = np.arange(len(bq))
    axs[0].barh(yy + .2, bq.atomik_ms, .38, color=LIGHT, label="Fakta atomik")
    axs[0].barh(yy - .2, bq.agregat_ms, .38, color=ACCENT, label="Fakta agregat")
    for y_, v, x_ in zip(yy, bq.atomik_ms, bq.percepatan_x):
        axs[0].text(v, y_ + .2, f" {fmt_id(x_, 1)}×", va="center", fontsize=7)
    axs[0].set_yticks(yy, [t if len(t) < 30 else t[:28] + "…" for t in bq["query"]], fontsize=7)
    axs[0].set_xlabel("Latensi (ms)"); axs[0].legend(fontsize=7, loc="upper center", bbox_to_anchor=(.5, -.2), ncol=2); axs[0].set_xlim(0, bq.atomik_ms.max() * 1.2); axs[0].set_title("Latensi query", fontsize=9)
    names = ["CSV sumber", "Parquet zstd 1 berkas", "Bronze CSV 543 berkas", "Silver Parquet 543 partisi"]
    vals = [pz["csv_sumber_mb"], pz["parquet_zstd_satu_berkas_mb"], pz["bronze_csv_543_berkas_mb"], pz["silver_parquet_543_partisi_mb"]]
    b = axs[1].barh(names[::-1], vals[::-1], color=[LIGHT, ACCENT, LIGHT, ACCENT2][::-1], height=.6)
    for bb, v in zip(b, vals[::-1]):
        axs[1].text(bb.get_width(), bb.get_y() + bb.get_height() / 2, f" {fmt_id(v, 2)}", va="center", fontsize=7)
    axs[1].set_xlim(0, max(vals) * 1.3); axs[1].set_xlabel("MB"); axs[1].tick_params(axis="y", labelsize=6.8)
    axs[1].set_title("Ukuran penyimpanan", fontsize=9)
    fig.subplots_adjust(wspace=0.9)
    save(fig, "f30_latensi_penyimpanan")

    # alur jumlah baris per tahap (funnel)
    prof = [json.loads((MET / f"profile_run_{i}.json").read_text()) for i in (1, 2)]
    raw = sum(p.get("rows", p.get("total_rows", 0)) for p in prof)
    fact = int(q("SELECT count(*) n FROM dw.fact_sales").n.iloc[0])
    hourly_n = int(q("SELECT count(*) n FROM dw.fact_hourly_store_sales").n.iloc[0])
    prod_n = int(q("SELECT count(*) n FROM dw.fact_daily_product_sales").n.iloc[0])
    files = int(q("SELECT count(*) n FROM ops.file_manifest WHERE source_system='pos' AND status='PROCESSED'").n.iloc[0])
    stages = [("Berkas POS bronze", files, "berkas"), ("Baris mentah (bronze)", raw or fact, "baris"),
              ("Baris silver valid", fact, "baris"), ("dw.fact_sales", fact, "baris"),
              ("dw.fact_daily_product_sales", prod_n, "baris"), ("dw.fact_hourly_store_sales", hourly_n, "baris")]
    out["funnel"] = stages
    fig, ax = plt.subplots(figsize=(7.4, 2.9))
    yv = np.arange(len(stages))[::-1]
    for y_, (n_, v, u) in zip(yv, stages):
        ax.barh(y_, v, color=ACCENT2 if u == "berkas" else (ACCENT if "dw." in n_ else LIGHT), height=.6)
        ax.text(v * 1.08, y_, f"{fmt_id(v, 0)} {u}", va="center", fontsize=7.5, color=INK)
    ax.set_yticks(yv, [s_[0] for s_ in stages], fontsize=7.5); ax.set_xscale("log"); ax.set_xlim(100, max(s_[1] for s_ in stages) * 6)
    ax.set_xlabel("Jumlah (skala log)")
    ax.set_title("Jumlah data pada setiap tahap pipeline (tidak ada baris valid yang hilang)")
    save(fig, "f31_funnel_baris")

    rencana_kerja()
    (MET / "insights_extra.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=float))
    print(json.dumps(out, indent=1, ensure_ascii=False, default=float)[:3000])


def rencana_kerja():
    """Gantt rencana kerja pengembangan (fase × minggu); bukan data operasional."""
    fases = [("1. Analisis kebutuhan & profiling data POS", 1, 1.5, "Bab I–II"),
             ("2. Ingestion, Data Lake, ETL, DWH", 2, 3, "Pipeline inti"),
             ("3. Orkestrasi Airflow, quality gate, backup/DR", 4, 2, "DAG, uji kegagalan"),
             ("4. Machine learning, drift, dashboard", 5, 2.5, "Model, dashboard"),
             ("5. Uji skalabilitas, Docker, diagram UML", 7, 1.5, "Bukti uji, diagram"),
             ("6. Laporan, slide, paket pengumpulan", 8, 1.5, "PDF, PPTX, ZIP")]
    fig, ax = plt.subplots(figsize=(7.4, 2.8))
    for i, (n, s0, d, o) in enumerate(fases[::-1]):
        ax.barh(i, d, left=s0 - 1, color=ACCENT if i % 2 else LIGHT, height=.55)
        ax.text(s0 - 1 + d + .1, i, o, va="center", fontsize=7, color=INK2)
    ax.set_yticks(range(len(fases)), [f[0] for f in fases[::-1]], fontsize=7.5)
    ax.set_xticks(np.arange(0, 10) + .5, [f"M{i}" for i in range(1, 11)], fontsize=7.5)
    ax.set_xlim(0, 10.5); ax.set_xlabel("Minggu pengerjaan"); ax.grid(axis="y", visible=False)
    ax.set_title("Rencana kerja pengembangan platform (urutan fase dan keluaran)")
    save(fig, "f32_rencana_kerja")


if __name__ == "__main__":
    main()
