-- =====================================================================
-- validation_queries.sql : query validasi DWH (dijalankan scripts/validate_dw.py)
-- =====================================================================
-- V01 jumlah baris & total pendapatan fakta atomik
SELECT 'V01' AS kode, count(*) AS baris, sum(quantity) AS unit, sum(revenue_idr) AS pendapatan_idr FROM dw.fact_sales;
-- V02 jumlah baris tiap tabel DWH
SELECT 'V02' kode, 'dim_date' tabel, count(*) FROM dw.dim_date UNION ALL
SELECT 'V02','dim_time',count(*) FROM dw.dim_time UNION ALL SELECT 'V02','dim_hour',count(*) FROM dw.dim_hour UNION ALL
SELECT 'V02','dim_store',count(*) FROM dw.dim_store UNION ALL SELECT 'V02','dim_product',count(*) FROM dw.dim_product UNION ALL
SELECT 'V02','fact_sales',count(*) FROM dw.fact_sales UNION ALL
SELECT 'V02','fact_hourly_store_sales',count(*) FROM dw.fact_hourly_store_sales UNION ALL
SELECT 'V02','fact_daily_product_sales',count(*) FROM dw.fact_daily_product_sales UNION ALL
SELECT 'V02','fact_weather_daily',count(*) FROM dw.fact_weather_daily UNION ALL
SELECT 'V02','product_price_variant',count(*) FROM dw.product_price_variant;
-- V03 integritas referensial: fakta tanpa dimensi (harus 0)
SELECT 'V03' kode,
  (SELECT count(*) FROM dw.fact_sales f LEFT JOIN dw.dim_product p USING(product_key) WHERE p.product_key IS NULL) orphan_product,
  (SELECT count(*) FROM dw.fact_sales f LEFT JOIN dw.dim_store s USING(store_key) WHERE s.store_key IS NULL) orphan_store,
  (SELECT count(*) FROM dw.fact_sales f LEFT JOIN dw.dim_date d USING(date_key) WHERE d.date_key IS NULL) orphan_date;
-- V04 rekonsiliasi fakta atomik vs agregat (harus sama)
SELECT 'V04' kode, (SELECT sum(revenue_idr) FROM dw.fact_sales) atomik,
       (SELECT sum(revenue_idr) FROM dw.fact_hourly_store_sales) agregat_jam,
       (SELECT sum(revenue_idr) FROM dw.fact_daily_product_sales) agregat_produk;
-- V05 rekonsiliasi dengan sumber: total nilai POS (dihitung di skrip) vs DWH
SELECT 'V05' kode, sum(quantity * unit_price_idr) dihitung_ulang, sum(revenue_idr) tersimpan FROM dw.fact_sales;
-- V06 pendapatan per cabang (Rupiah)
SELECT 'V06' kode, s.store_name, s.city, count(*) transaksi, sum(f.revenue_idr) pendapatan_idr,
       round(100.0*sum(f.revenue_idr)/sum(sum(f.revenue_idr)) over (),2) porsi_pct
FROM dw.fact_sales f JOIN dw.dim_store s USING(store_key) GROUP BY 2,3 ORDER BY 5 DESC;
-- V07 pendapatan per bulan
SELECT 'V07' kode, d.month_num, d.month_name_id, sum(h.revenue_idr) pendapatan_idr, sum(h.transactions) transaksi
FROM dw.fact_hourly_store_sales h JOIN dw.dim_date d USING(date_key) GROUP BY 2,3 ORDER BY 2;
-- V08 lineage: berkas sumber per status
SELECT 'V08' kode, source_system, status, count(*) berkas, sum(row_count) baris FROM ops.file_manifest GROUP BY 2,3 ORDER BY 2,3;
-- V09 ringkasan data quality per tahap
SELECT 'V09' kode, stage, status, count(*) FROM ops.dq_result GROUP BY 2,3 ORDER BY 2,3;
-- V10 status run pipeline
SELECT 'V10' kode, run_id, trigger_type, status, duration_s, rows_ingested, rows_loaded FROM ops.v_run_summary ORDER BY run_id;
