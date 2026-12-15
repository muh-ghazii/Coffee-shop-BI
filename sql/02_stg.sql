-- =====================================================================
-- 02_stg.sql : staging (salinan batch silver sebelum masuk DWH)
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS stg;

CREATE UNLOGGED TABLE IF NOT EXISTS stg.sales_batch (
    transaction_id      BIGINT       NOT NULL,
    business_date       DATE         NOT NULL,
    transaction_time    TIME         NOT NULL,
    hour_of_day         SMALLINT     NOT NULL,
    store_id_src        INTEGER      NOT NULL,
    product_id_src      INTEGER      NOT NULL,
    product_category    TEXT         NOT NULL,
    product_type        TEXT         NOT NULL,
    product_detail      TEXT         NOT NULL,
    product_size        TEXT,
    product_group       TEXT         NOT NULL,
    quantity            INTEGER      NOT NULL,
    unit_price_src      NUMERIC(10,2) NOT NULL,
    unit_price_idr      NUMERIC(14,0) NOT NULL,
    revenue_idr         NUMERIC(16,0) NOT NULL,
    price_changed_flag  BOOLEAN      NOT NULL DEFAULT false,
    file_id             BIGINT,
    run_id              BIGINT
);

CREATE UNLOGGED TABLE IF NOT EXISTS stg.weather_batch (
    city                TEXT    NOT NULL,
    weather_date        DATE    NOT NULL,
    temp_max_c          NUMERIC(5,2),
    temp_min_c          NUMERIC(5,2),
    precipitation_mm    NUMERIC(7,2),
    rain_hours          NUMERIC(5,1),
    weather_code        SMALLINT
);
