"""Tampilkan ringkasan hasil model machine learning (HANYA MEMBACA, tidak melatih ulang).

Sumber:
- Tabel ml.* di Data Warehouse (role read-only `bi`): model terpilih, metrik, prediksi,
  rekomendasi barista, feature importance, clustering, drift.
- reports/metrics/forecast_comparison.csv: perbandingan seluruh model (baseline vs ML).

Jalankan (lewat Docker):
    python scripts/show_model_results.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from marcapada.db import read_sql  # noqa: E402

pd.set_option("display.width", 160)
pd.set_option("display.max_columns", 20)
pd.set_option("display.max_rows", 60)


def q(sql: str) -> pd.DataFrame:
    return read_sql(sql, role="bi")


def judul(teks: str) -> None:
    print("\n" + "=" * 78)
    print(teks)
    print("=" * 78)


def main() -> int:
    # 1. Model terpilih -----------------------------------------------------
    judul("1. MODEL PRAKIRAAN TERPILIH (ml.model_registry)")
    reg = q("""SELECT model_id, model_name, model_version, train_start, train_end,
                      test_start, test_end, trained_at
               FROM ml.model_registry
               WHERE experiment = 'forecast_hourly' AND is_selected""")
    if reg.empty:
        print("Belum ada model terpilih. Jalankan pipeline ML terlebih dahulu.")
        return 1
    m = reg.iloc[0]
    mid = int(m.model_id)
    print(f"Model     : {m.model_name} (versi {m.model_version}, model_id={mid})")
    print(f"Data latih: {m.train_start} s.d. {m.train_end}")
    print(f"Data uji  : {m.test_start} s.d. {m.test_end} (hold-out, tidak dipakai saat latih)")

    met = q(f"""SELECT split_name, metric_name, metric_value FROM ml.model_metric
                WHERE model_id = {mid}""")
    piv = met.pivot(index="metric_name", columns="split_name", values="metric_value")
    print("\nMetrik evaluasi (cv = validasi silang, test = hold-out per jam, test_daily = harian):")
    print(piv.round(3).to_string())

    # 2. Perbandingan model ---------------------------------------------------
    judul("2. PERBANDINGAN MODEL: BASELINE vs MACHINE LEARNING (forecast_comparison.csv)")
    comp = pd.read_csv(ROOT / "reports" / "metrics" / "forecast_comparison.csv")
    cols = ["model", "cv_WAPE", "test_WAPE", "test_MAE", "test_RMSE", "test_R2", "selected"]
    tabel = comp[cols].sort_values("test_WAPE").reset_index(drop=True)
    print(tabel.round(3).to_string(index=False))
    base = comp.loc[comp.model.str.startswith("B")].sort_values("test_WAPE").iloc[0]
    best = comp.loc[comp.selected.astype(str).str.lower() == "true"].iloc[0]
    turun = (base.test_WAPE - best.test_WAPE) / base.test_WAPE * 100
    print(f"\nBaseline terbaik {base.model}: WAPE {base.test_WAPE:.1f}%  ->  "
          f"{best.model}: WAPE {best.test_WAPE:.1f}%  (galat turun {turun:.0f}%)")
    print("WAPE = total |aktual - prediksi| / total aktual. Semakin kecil semakin baik.")

    # 3. Feature importance ---------------------------------------------------
    judul("3. FITUR PALING BERPENGARUH (ml.feature_importance, 10 teratas)")
    fi = q(f"""SELECT feature_name, importance FROM ml.feature_importance
               WHERE model_id = {mid} ORDER BY importance DESC LIMIT 10""")
    for _, r in fi.iterrows():
        bar = "#" * int(round(r.importance * 100))
        print(f"{r.feature_name:<28} {r.importance:6.3f}  {bar}")

    # 4. Aktual vs prediksi ---------------------------------------------------
    judul("4. CONTOH AKTUAL vs PREDIKSI (hari terakhir data uji, per jam, unit terjual)")
    ap = q(f"""SELECT s.store_name AS cabang, f.hour_key AS jam,
                      f.actual_qty AS aktual, f.predicted_qty AS prediksi
               FROM ml.forecast_hourly f JOIN dw.dim_store s USING (store_key)
               WHERE f.model_id = {mid} AND f.forecast_type = 'backtest'
                 AND f.forecast_date = (SELECT max(forecast_date) FROM ml.forecast_hourly
                                        WHERE model_id = {mid} AND forecast_type = 'backtest')
               ORDER BY s.store_name, f.hour_key""")
    if ap.empty:
        print("Tidak ada data backtest.")
    else:
        tgl = q(f"""SELECT max(forecast_date) AS d FROM ml.forecast_hourly
                    WHERE model_id = {mid} AND forecast_type = 'backtest'""").d.iloc[0]
        print(f"Tanggal: {tgl}")
        ap[["aktual", "prediksi"]] = ap[["aktual", "prediksi"]].astype(float)
        wide = ap.pivot(index="jam", columns="cabang", values=["aktual", "prediksi"]).round(1)
        print(wide.to_string())
        tot = ap.groupby("cabang")[["aktual", "prediksi"]].sum().round(0)
        tot["selisih_%"] = ((tot.prediksi - tot.aktual) / tot.aktual * 100).round(1)
        print("\nTotal sehari per cabang:")
        print(tot.to_string())

    # 5. Rekomendasi barista --------------------------------------------------
    judul("5. REKOMENDASI JUMLAH BARISTA (ml.staffing_plan, hari pertama rencana)")
    sp = q("""SELECT s.store_name AS cabang, p.plan_date, p.hour_key AS jam,
                     p.predicted_qty AS prediksi_unit, p.recommended_barista AS barista
              FROM ml.staffing_plan p JOIN dw.dim_store s USING (store_key)
              WHERE p.plan_date = (SELECT min(plan_date) FROM ml.staffing_plan)
              ORDER BY s.store_name, p.hour_key""")
    if sp.empty:
        print("Belum ada rencana barista.")
    else:
        print(f"Tanggal rencana: {sp.plan_date.iloc[0]}")
        print(sp.pivot(index="jam", columns="cabang", values="barista").to_string())

    # 6. Segmentasi produk ----------------------------------------------------
    judul("6. SEGMENTASI PRODUK K-MEANS (ml.cluster_evaluation & ml.product_cluster)")
    ce = q("""SELECT algorithm, k, silhouette, davies_bouldin, is_selected
              FROM ml.cluster_evaluation WHERE algorithm = 'kmeans' ORDER BY k""")
    print(ce.round(3).to_string(index=False))
    pc = q("""SELECT cluster_id, cluster_label, count(*) AS jumlah_produk,
                     round(sum(revenue_idr)/1e6, 1) AS pendapatan_juta_rp
              FROM ml.product_cluster GROUP BY cluster_id, cluster_label ORDER BY cluster_id""")
    print("\nRingkasan segmen:")
    print(pc.to_string(index=False))

    # 7. Drift ----------------------------------------------------------------
    judul("7. DATA DRIFT (ml.drift_report, PSI: <0,1 stabil; 0,1-0,25 waspada; >0,25 drift)")
    dr = q("""SELECT reference_window, current_window, feature_name,
                     round(psi::numeric, 3) AS psi, drift_status
              FROM ml.drift_report
              WHERE generated_at = (SELECT max(generated_at) FROM ml.drift_report)
              ORDER BY psi DESC""")
    print(dr.to_string(index=False) if not dr.empty else "Belum ada laporan drift.")

    print("\nSelesai. Grafik pendukung ada di reports/figures/ (f07, f08, f09, f10, f11, f12, f24).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
