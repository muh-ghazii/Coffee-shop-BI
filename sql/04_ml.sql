-- =====================================================================
-- 04_ml.sql : hasil Machine Learning / Advanced Analytics
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS ml;

CREATE TABLE IF NOT EXISTS ml.model_registry (
    model_id        BIGSERIAL PRIMARY KEY,
    experiment      TEXT NOT NULL,           -- forecast_hourly / product_cluster
    model_name      TEXT NOT NULL,
    model_version   TEXT NOT NULL,
    trained_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    train_start     DATE, train_end DATE,
    test_start      DATE, test_end  DATE,
    features        JSONB,
    params          JSONB,
    is_selected     BOOLEAN NOT NULL DEFAULT false,
    artifact_path   TEXT,
    notes           TEXT
);

CREATE TABLE IF NOT EXISTS ml.model_metric (
    model_id        BIGINT REFERENCES ml.model_registry(model_id) ON DELETE CASCADE,
    split_name      TEXT NOT NULL,            -- cv / test / test_daily
    metric_name     TEXT NOT NULL,
    metric_value    DOUBLE PRECISION,
    PRIMARY KEY (model_id, split_name, metric_name)
);

-- Prakiraan per cabang per jam: backtest (actual vs prediction) dan masa depan
CREATE TABLE IF NOT EXISTS ml.forecast_hourly (
    model_id        BIGINT REFERENCES ml.model_registry(model_id) ON DELETE CASCADE,
    forecast_type   TEXT NOT NULL CHECK (forecast_type IN ('backtest','future')),
    store_key       INTEGER NOT NULL,
    forecast_date   DATE NOT NULL,
    hour_key        SMALLINT NOT NULL,
    actual_qty      NUMERIC(10,2),
    predicted_qty   NUMERIC(10,2) NOT NULL,
    PRIMARY KEY (model_id, forecast_type, store_key, forecast_date, hour_key)
);

-- Rencana staf hasil prakiraan (keputusan operasional)
CREATE TABLE IF NOT EXISTS ml.staffing_plan (
    store_key           INTEGER NOT NULL,
    plan_date           DATE NOT NULL,
    hour_key            SMALLINT NOT NULL,
    predicted_qty       NUMERIC(10,2) NOT NULL,
    recommended_barista SMALLINT NOT NULL,
    generated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (store_key, plan_date, hour_key)
);

CREATE TABLE IF NOT EXISTS ml.product_cluster (
    product_key     INTEGER PRIMARY KEY,
    cluster_id      SMALLINT NOT NULL,
    cluster_label   TEXT NOT NULL,
    revenue_idr     NUMERIC(16,0),
    quantity        INTEGER,
    avg_price_idr   NUMERIC(14,0),
    morning_share   NUMERIC(6,4),
    weekend_share   NUMERIC(6,4),
    growth_ratio    NUMERIC(8,4),
    daily_cv        NUMERIC(8,4),
    generated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ml.cluster_evaluation (
    algorithm       TEXT NOT NULL,
    k               SMALLINT NOT NULL,
    silhouette      DOUBLE PRECISION,
    davies_bouldin  DOUBLE PRECISION,
    calinski        DOUBLE PRECISION,
    inertia         DOUBLE PRECISION,
    is_selected     BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (algorithm, k)
);

CREATE TABLE IF NOT EXISTS ml.drift_report (
    report_id       BIGSERIAL PRIMARY KEY,
    reference_window TEXT NOT NULL,
    current_window  TEXT NOT NULL,
    feature_name    TEXT NOT NULL,
    psi             DOUBLE PRECISION,
    ks_statistic    DOUBLE PRECISION,
    ks_pvalue       DOUBLE PRECISION,
    drift_status    TEXT NOT NULL CHECK (drift_status IN ('STABIL','WASPADA','DRIFT')),
    generated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ml.feature_importance (
    model_id        BIGINT REFERENCES ml.model_registry(model_id) ON DELETE CASCADE,
    feature_name    TEXT NOT NULL,
    importance      DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (model_id, feature_name)
);
