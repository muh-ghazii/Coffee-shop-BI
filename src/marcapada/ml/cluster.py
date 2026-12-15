"""Segmentasi produk (clustering) untuk prioritas stok & promosi.

Fitur per produk (dari DWH): log pendapatan, log unit, log harga rata-rata,
porsi penjualan pagi (06-10), porsi akhir pekan, rasio pertumbuhan (Mei-Jun vs
Jan-Feb), koefisien variasi penjualan harian. Dibandingkan K-Means vs
Agglomerative (Ward) untuk k = 2..8 dengan Silhouette, Davies-Bouldin,
Calinski-Harabasz, dan inertia (elbow).
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.metrics import calinski_harabasz_score, davies_bouldin_score, silhouette_score
from sklearn.preprocessing import StandardScaler
from sqlalchemy import text

from ..config import get_settings
from ..db import copy_dataframe, get_engine, read_sql
from ..ops import record_lineage, tracked_task

log = logging.getLogger("marcapada.ml.cluster")
FEATURES = ["log_revenue", "log_quantity", "log_avg_price", "morning_share", "weekend_share",
            "growth_ratio", "daily_cv"]
MIN_K_BUSINESS = 3  # minimal segmen yang dapat ditindaklanjuti


def product_features() -> pd.DataFrame:
    q = """
    SELECT p.product_key, p.product_name, p.product_category, p.product_group,
           SUM(f.revenue_idr)::float revenue_idr, SUM(f.quantity)::float quantity,
           SUM(f.revenue_idr)::float / SUM(f.quantity) avg_price_idr,
           SUM(CASE WHEN f.hour_key BETWEEN 6 AND 10 THEN f.quantity ELSE 0 END)::float / SUM(f.quantity) morning_share,
           SUM(CASE WHEN d.is_weekend THEN f.quantity ELSE 0 END)::float / SUM(f.quantity) weekend_share,
           (SUM(CASE WHEN d.month_num IN (5,6) THEN f.quantity ELSE 0 END)::float + 1)
             / (SUM(CASE WHEN d.month_num IN (1,2) THEN f.quantity ELSE 0 END)::float + 1) growth_ratio
    FROM dw.fact_sales f JOIN dw.dim_product p USING (product_key) JOIN dw.dim_date d USING (date_key)
    GROUP BY 1,2,3,4"""
    df = read_sql(q, role="ml")
    daily = read_sql("SELECT product_key, date_key, SUM(quantity) q FROM dw.fact_daily_product_sales GROUP BY 1,2", role="ml")
    ndays = daily["date_key"].nunique()
    cv = daily.groupby("product_key")["q"].agg(lambda s: np.std(np.r_[s.values, np.zeros(ndays - len(s))]) /
                                               (s.sum() / ndays))
    df = df.merge(cv.rename("daily_cv"), left_on="product_key", right_index=True)
    df["log_revenue"] = np.log1p(df.revenue_idr)
    df["log_quantity"] = np.log1p(df.quantity)
    df["log_avg_price"] = np.log(df.avg_price_idr)
    return df


def _label(c: pd.Series, overall: pd.DataFrame) -> str:
    """Nama segmen berbasis data: tingkat volume, harga, orientasi waktu, stabilitas."""
    def lvl(v, col):
        q1, q2 = overall[col].quantile([1 / 3, 2 / 3])
        return "rendah" if v < q1 else ("sedang" if v < q2 else "tinggi")
    vol = lvl(c.log_quantity, "log_quantity")
    price = lvl(c.log_avg_price, "log_avg_price")
    pagi = "dominan pagi" if c.morning_share >= overall.morning_share.quantile(0.6) else "merata sepanjang hari"
    stab = "stabil" if c.daily_cv <= overall.daily_cv.median() else "fluktuatif"
    return f"Volume {vol}, harga {price}, {pagi}, {stab}"


@tracked_task("ml_cluster")
def run_clustering(run_id: int) -> dict:
    s = get_settings()
    df = product_features()
    X = StandardScaler().fit_transform(df[FEATURES])
    rows = []
    for k in range(2, 9):
        km = KMeans(n_clusters=k, n_init=20, random_state=42).fit(X)
        rows.append({"algorithm": "kmeans", "k": k, "silhouette": silhouette_score(X, km.labels_),
                     "davies_bouldin": davies_bouldin_score(X, km.labels_),
                     "calinski": calinski_harabasz_score(X, km.labels_), "inertia": km.inertia_})
        ag = AgglomerativeClustering(n_clusters=k, linkage="ward").fit(X)
        rows.append({"algorithm": "agglomerative_ward", "k": k, "silhouette": silhouette_score(X, ag.labels_),
                     "davies_bouldin": davies_bouldin_score(X, ag.labels_),
                     "calinski": calinski_harabasz_score(X, ag.labels_), "inertia": None})
    ev = pd.DataFrame(rows)
    # pilih K-Means dengan silhouette terbaik pada k >= MIN_K_BUSINESS (interpretasi bisnis)
    cand = ev[(ev.algorithm == "kmeans") & (ev.k >= MIN_K_BUSINESS) & (ev.k <= 6)].sort_values("silhouette", ascending=False)
    best_k = int(cand.iloc[0]["k"])
    ev["is_selected"] = (ev.algorithm == "kmeans") & (ev.k == best_k)
    km = KMeans(n_clusters=best_k, n_init=20, random_state=42).fit(X)
    df["cluster_id"] = km.labels_
    cent = df.groupby("cluster_id")[FEATURES].mean()
    labels = {cid: _label(cent.loc[cid], df) for cid in cent.index}
    # pastikan label unik
    seen = {}
    for cid in sorted(labels, key=lambda c: -cent.loc[c, "log_revenue"]):
        base = labels[cid]
        seen[base] = seen.get(base, 0) + 1
        labels[cid] = base if seen[base] == 1 else f"{base} ({seen[base]})"
    df["cluster_label"] = df.cluster_id.map(labels)
    (s.reports_dir / "metrics").mkdir(parents=True, exist_ok=True)
    ev.to_csv(s.reports_dir / "metrics" / "cluster_evaluation.csv", index=False)
    summary = df.groupby(["cluster_id", "cluster_label"]).agg(
        n_produk=("product_key", "size"), pendapatan_idr=("revenue_idr", "sum"), unit=("quantity", "sum"),
        harga_rata2=("avg_price_idr", "mean"), porsi_pagi=("morning_share", "mean"),
        porsi_akhir_pekan=("weekend_share", "mean"), pertumbuhan=("growth_ratio", "mean"),
        cv_harian=("daily_cv", "mean")).reset_index()
    summary.to_csv(s.reports_dir / "metrics" / "cluster_summary.csv", index=False)
    df.to_csv(s.reports_dir / "metrics" / "product_clusters.csv", index=False)
    with get_engine("ml").begin() as c:
        c.execute(text("TRUNCATE ml.product_cluster, ml.cluster_evaluation"))
        out = df[["product_key", "cluster_id", "cluster_label", "revenue_idr", "quantity", "avg_price_idr",
                  "morning_share", "weekend_share", "growth_ratio", "daily_cv"]].copy()
        out["revenue_idr"] = out.revenue_idr.round(0)
        out["avg_price_idr"] = out.avg_price_idr.round(0)
        out["quantity"] = out.quantity.astype(int)
        copy_dataframe(c, out, "ml.product_cluster", list(out.columns))
        copy_dataframe(c, ev, "ml.cluster_evaluation", list(ev.columns))
    record_lineage(run_id, "dw.fact_sales+dw.dim_product", "ml.product_cluster", f"KMeans k={best_k}", len(df))
    sel = ev[ev.is_selected].iloc[0]
    return {"rows_in": len(df), "rows_out": best_k,
            "message": f"KMeans k={best_k}: silhouette {sel.silhouette:.3f}, DBI {sel.davies_bouldin:.3f}"}
