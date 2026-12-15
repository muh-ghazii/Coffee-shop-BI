-- =====================================================================
-- 05_mart.sql : Data Mart (lapisan OLAP untuk dashboard & ML)
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS mart;

-- Mart 1: penjualan harian per cabang (KPI manajemen)
CREATE OR REPLACE VIEW mart.sales_daily_store AS
SELECT d.full_date, d.date_key, d.year_num, d.month_num, d.month_name_id, d.iso_week,
       d.day_of_week, d.day_name_id, d.is_weekend, d.is_holiday, d.holiday_name,
       d.is_cuti_bersama, d.is_payday_window,
       s.store_key, s.store_code, s.store_name, s.city,
       SUM(h.transactions)            AS transactions,
       SUM(h.quantity)                AS quantity,
       SUM(h.revenue_idr)             AS revenue_idr,
       ROUND(SUM(h.revenue_idr) / NULLIF(SUM(h.transactions),0)) AS avg_ticket_idr,
       w.temp_max_c, w.precipitation_mm, w.is_rainy_day
FROM dw.fact_hourly_store_sales h
JOIN dw.dim_date  d ON d.date_key  = h.date_key
JOIN dw.dim_store s ON s.store_key = h.store_key
LEFT JOIN dw.fact_weather_daily w ON w.date_key = h.date_key AND w.store_key = h.store_key
GROUP BY d.full_date, d.date_key, d.year_num, d.month_num, d.month_name_id, d.iso_week,
         d.day_of_week, d.day_name_id, d.is_weekend, d.is_holiday, d.holiday_name,
         d.is_cuti_bersama, d.is_payday_window,
         s.store_key, s.store_code, s.store_name, s.city,
         w.temp_max_c, w.precipitation_mm, w.is_rainy_day;

-- Mart 2: profil per jam per cabang (dasar penjadwalan staf & ML)
CREATE OR REPLACE VIEW mart.hourly_store AS
SELECT d.full_date, d.date_key, d.day_of_week, d.day_name_id, d.is_weekend, d.is_holiday,
       d.is_cuti_bersama, d.is_payday_window,
       h.hour_key, hr.hour_label, hr.day_part, hr.is_peak_hour,
       s.store_key, s.store_code, s.store_name, s.city,
       h.transactions, h.quantity, h.revenue_idr
FROM dw.fact_hourly_store_sales h
JOIN dw.dim_date  d  ON d.date_key  = h.date_key
JOIN dw.dim_hour  hr ON hr.hour_key = h.hour_key
JOIN dw.dim_store s  ON s.store_key = h.store_key;

-- Mart 3: kinerja produk harian per cabang
CREATE OR REPLACE VIEW mart.product_daily AS
SELECT d.full_date, d.date_key, d.month_num, d.is_weekend,
       s.store_key, s.store_name, s.city,
       p.product_key, p.product_id_src, p.product_name, p.product_type, p.product_category,
       p.product_group, p.product_size,
       f.transactions, f.quantity, f.revenue_idr, f.avg_price_idr
FROM dw.fact_daily_product_sales f
JOIN dw.dim_date    d ON d.date_key    = f.date_key
JOIN dw.dim_store   s ON s.store_key   = f.store_key
JOIN dw.dim_product p ON p.product_key = f.product_key;

-- Mart 4: hasil ML untuk dashboard (actual vs prediction model terpilih)
CREATE OR REPLACE VIEW mart.forecast_vs_actual AS
SELECT r.model_name, f.forecast_type, f.forecast_date, f.hour_key,
       s.store_key, s.store_name, s.city, f.actual_qty, f.predicted_qty
FROM ml.forecast_hourly f
JOIN ml.model_registry r ON r.model_id = f.model_id AND r.is_selected
JOIN dw.dim_store s ON s.store_key = f.store_key;
