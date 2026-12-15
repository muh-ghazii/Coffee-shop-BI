-- =====================================================================
-- 03_dw.sql : Data Warehouse (Galaxy Schema / Fact Constellation)
-- 5 dimensi (dim_date, dim_time, dim_hour, dim_store, dim_product)
-- 4 fakta  (fact_sales, fact_hourly_store_sales, fact_daily_product_sales,
--           fact_weather_daily) + ringkasan varian harga produk
-- Seluruh nilai uang dalam Rupiah (IDR)
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS dw;

-- ---------------------------------------------------------------- DIM DATE
CREATE TABLE IF NOT EXISTS dw.dim_date (
    date_key          INTEGER PRIMARY KEY,            -- yyyymmdd (smart key)
    full_date         DATE    NOT NULL UNIQUE,
    day_of_month      SMALLINT NOT NULL,
    month_num         SMALLINT NOT NULL,
    month_name_id     TEXT    NOT NULL,                -- Januari..Desember
    quarter_num       SMALLINT NOT NULL,
    year_num          SMALLINT NOT NULL,
    iso_week          SMALLINT NOT NULL,
    day_of_week       SMALLINT NOT NULL,              -- 1 = Senin ... 7 = Minggu
    day_name_id       TEXT    NOT NULL,                -- Senin..Minggu
    is_weekend        BOOLEAN NOT NULL,
    is_holiday        BOOLEAN NOT NULL DEFAULT false, -- libur nasional
    holiday_name      TEXT,
    is_cuti_bersama   BOOLEAN NOT NULL DEFAULT false,
    is_ramadan        BOOLEAN NOT NULL DEFAULT false,
    is_payday_window  BOOLEAN NOT NULL DEFAULT false  -- tgl 25 s.d. tgl 2 (periode gajian)
);

-- ---------------------------------------------------------------- DIM TIME (menit)
CREATE TABLE IF NOT EXISTS dw.dim_time (
    time_key          INTEGER PRIMARY KEY,            -- HHMM
    time_of_day       TIME    NOT NULL UNIQUE,
    hour_of_day       SMALLINT NOT NULL,
    minute_of_hour    SMALLINT NOT NULL,
    day_part          TEXT    NOT NULL                -- Pagi/Siang/Sore/Malam
);

-- ---------------------------------------------------------------- DIM HOUR (shrunken dari dim_time)
CREATE TABLE IF NOT EXISTS dw.dim_hour (
    hour_key          SMALLINT PRIMARY KEY,           -- 0..23
    hour_label        TEXT     NOT NULL,              -- '07:00-07:59'
    day_part          TEXT     NOT NULL,
    is_peak_hour      BOOLEAN  NOT NULL DEFAULT false -- 07:00-10:59
);

-- ---------------------------------------------------------------- DIM STORE (SCD Tipe 1)
CREATE TABLE IF NOT EXISTS dw.dim_store (
    store_key         SERIAL  PRIMARY KEY,            -- surrogate key
    store_id_src      INTEGER NOT NULL UNIQUE,        -- natural key dari POS
    store_code        TEXT    NOT NULL UNIQUE,        -- MCP-BJM / MCP-BJB / MCP-KTB
    store_name        TEXT    NOT NULL,
    city              TEXT    NOT NULL,
    province          TEXT    NOT NULL,
    latitude          NUMERIC(9,5),
    longitude         NUMERIC(9,5),
    open_time         TIME,
    close_time        TIME,
    timezone          TEXT    NOT NULL DEFAULT 'Asia/Makassar',
    source_location   TEXT,                           -- nama lokasi cabang di sistem POS (lineage)
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- DIM PRODUCT (SCD Tipe 1 atribut)
CREATE TABLE IF NOT EXISTS dw.dim_product (
    product_key       SERIAL  PRIMARY KEY,
    product_id_src    INTEGER NOT NULL UNIQUE,
    product_name      TEXT    NOT NULL,               -- product_detail
    product_type      TEXT    NOT NULL,
    product_category  TEXT    NOT NULL,
    product_group     TEXT    NOT NULL,               -- Minuman / Makanan / Ritel / Add-on
    product_size      TEXT,                           -- Sm / Rg / Lg
    standard_price_idr NUMERIC(14,0),                 -- harga modus (paling sering)
    first_sold_date   DATE,
    last_sold_date    DATE,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Varian harga produk. Profiling menunjukkan 15 produk memiliki >1 harga yang
-- BERLAKU BERSAMAAN sepanjang periode (bukan perubahan kronologis), sehingga
-- SCD Tipe 2 berbasis valid_from/valid_to tidak tepat. Harga transaksi disimpan
-- di fakta; tabel ini merangkum varian harga per produk per cabang.
CREATE TABLE IF NOT EXISTS dw.product_price_variant (
    product_key       INTEGER NOT NULL REFERENCES dw.dim_product(product_key),
    store_key         INTEGER NOT NULL REFERENCES dw.dim_store(store_key),
    unit_price_idr    NUMERIC(14,0) NOT NULL,
    transactions      INTEGER NOT NULL,
    first_date        DATE NOT NULL,
    last_date         DATE NOT NULL,
    is_standard_price BOOLEAN NOT NULL,
    PRIMARY KEY (product_key, store_key, unit_price_idr)
);

-- ---------------------------------------------------------------- FACT SALES (atomik)
-- Grain: satu baris item transaksi POS (satu transaction_id)
CREATE TABLE IF NOT EXISTS dw.fact_sales (
    sales_key         BIGSERIAL PRIMARY KEY,
    transaction_id    BIGINT  NOT NULL UNIQUE,         -- degenerate dimension
    date_key          INTEGER NOT NULL REFERENCES dw.dim_date(date_key),
    time_key          INTEGER NOT NULL REFERENCES dw.dim_time(time_key),
    hour_key          SMALLINT NOT NULL REFERENCES dw.dim_hour(hour_key),
    store_key         INTEGER NOT NULL REFERENCES dw.dim_store(store_key),
    product_key       INTEGER NOT NULL REFERENCES dw.dim_product(product_key),
    quantity          INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_idr    NUMERIC(14,0) NOT NULL CHECK (unit_price_idr > 0),
    revenue_idr       NUMERIC(16,0) NOT NULL CHECK (revenue_idr > 0),
    file_id           BIGINT,                          -- lineage ke ops.file_manifest
    load_run_id       BIGINT,
    loaded_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_fs_date_store ON dw.fact_sales(date_key, store_key);
CREATE INDEX IF NOT EXISTS ix_fs_product    ON dw.fact_sales(product_key);
CREATE INDEX IF NOT EXISTS ix_fs_hour       ON dw.fact_sales(hour_key);

-- ---------------------------------------------------------------- FACT HOURLY STORE (periodic snapshot)
-- Grain: satu cabang x satu jam x satu tanggal
CREATE TABLE IF NOT EXISTS dw.fact_hourly_store_sales (
    date_key          INTEGER  NOT NULL REFERENCES dw.dim_date(date_key),
    hour_key          SMALLINT NOT NULL REFERENCES dw.dim_hour(hour_key),
    store_key         INTEGER  NOT NULL REFERENCES dw.dim_store(store_key),
    transactions      INTEGER  NOT NULL,
    quantity          INTEGER  NOT NULL,
    revenue_idr       NUMERIC(16,0) NOT NULL,
    PRIMARY KEY (date_key, hour_key, store_key)
);

-- ---------------------------------------------------------------- FACT DAILY PRODUCT (periodic snapshot)
-- Grain: satu produk x satu cabang x satu tanggal
CREATE TABLE IF NOT EXISTS dw.fact_daily_product_sales (
    date_key          INTEGER NOT NULL REFERENCES dw.dim_date(date_key),
    store_key         INTEGER NOT NULL REFERENCES dw.dim_store(store_key),
    product_key       INTEGER NOT NULL REFERENCES dw.dim_product(product_key),
    transactions      INTEGER NOT NULL,
    quantity          INTEGER NOT NULL,
    revenue_idr       NUMERIC(16,0) NOT NULL,
    avg_price_idr     NUMERIC(14,0) NOT NULL,
    PRIMARY KEY (date_key, store_key, product_key)
);

-- ---------------------------------------------------------------- FACT WEATHER DAILY (sumber eksternal API)
-- Grain: satu kota cabang x satu tanggal
CREATE TABLE IF NOT EXISTS dw.fact_weather_daily (
    date_key          INTEGER NOT NULL REFERENCES dw.dim_date(date_key),
    store_key         INTEGER NOT NULL REFERENCES dw.dim_store(store_key),
    temp_max_c        NUMERIC(5,2),
    temp_min_c        NUMERIC(5,2),
    precipitation_mm  NUMERIC(7,2),
    rain_hours        NUMERIC(5,1),
    weather_code      SMALLINT,
    is_rainy_day      BOOLEAN,
    PRIMARY KEY (date_key, store_key)
);
