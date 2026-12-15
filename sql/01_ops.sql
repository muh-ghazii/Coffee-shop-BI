-- =====================================================================
-- 01_ops.sql : metadata operasional, logging, data quality, lineage
-- Platform Big Data Coffee Shop Marcapada (Kalimantan Selatan)
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS ops;

CREATE TABLE IF NOT EXISTS ops.pipeline_run (
    run_id          BIGSERIAL PRIMARY KEY,
    dag_run_id      TEXT,
    logical_date    DATE,
    trigger_type    TEXT NOT NULL DEFAULT 'manual',       -- airflow / cli / test
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ,
    status          TEXT NOT NULL DEFAULT 'RUNNING'
                    CHECK (status IN ('RUNNING','SUCCESS','DEGRADED','FAILED','SKIPPED')),
    rows_ingested   INTEGER DEFAULT 0,
    rows_loaded     INTEGER DEFAULT 0,
    message         TEXT
);

CREATE TABLE IF NOT EXISTS ops.task_log (
    task_log_id     BIGSERIAL PRIMARY KEY,
    run_id          BIGINT REFERENCES ops.pipeline_run(run_id),
    task_name       TEXT NOT NULL,
    attempt         INTEGER NOT NULL DEFAULT 1,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ,
    duration_s      NUMERIC(12,3),
    status          TEXT NOT NULL CHECK (status IN ('RUNNING','SUCCESS','FAILED','SKIPPED','DEGRADED')),
    rows_in         INTEGER,
    rows_out        INTEGER,
    message         TEXT
);
CREATE INDEX IF NOT EXISTS ix_task_log_run ON ops.task_log(run_id);

CREATE TABLE IF NOT EXISTS ops.file_manifest (
    file_id         BIGSERIAL PRIMARY KEY,
    source_system   TEXT NOT NULL,          -- pos / holiday / weather / reference
    file_name       TEXT NOT NULL,
    bronze_key      TEXT NOT NULL,
    sha256          CHAR(64) NOT NULL,
    size_bytes      BIGINT NOT NULL,
    row_count       INTEGER,
    business_date   DATE,
    store_id_src    INTEGER,
    status          TEXT NOT NULL DEFAULT 'INGESTED'
                    CHECK (status IN ('INGESTED','PROCESSED','QUARANTINED','DUPLICATE')),
    run_id          BIGINT REFERENCES ops.pipeline_run(run_id),
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at    TIMESTAMPTZ,
    note            TEXT
);
-- satu isi berkas (checksum) hanya boleh diproses sekali -> ingestion idempoten
CREATE UNIQUE INDEX IF NOT EXISTS ux_manifest_sha
    ON ops.file_manifest(source_system, sha256) WHERE status <> 'DUPLICATE';

CREATE TABLE IF NOT EXISTS ops.dq_result (
    dq_id           BIGSERIAL PRIMARY KEY,
    run_id          BIGINT REFERENCES ops.pipeline_run(run_id),
    stage           TEXT NOT NULL,          -- pre_load / post_load
    check_name      TEXT NOT NULL,
    dimension       TEXT NOT NULL,          -- completeness/validity/uniqueness/consistency/integrity/accuracy/timeliness
    table_name      TEXT,
    total_rows      BIGINT,
    failed_rows     BIGINT,
    pass_rate       NUMERIC(7,4),
    threshold       NUMERIC(7,4),
    status          TEXT NOT NULL CHECK (status IN ('PASS','WARN','FAIL')),
    details         TEXT,
    checked_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.quarantine_row (
    quarantine_id   BIGSERIAL PRIMARY KEY,
    run_id          BIGINT REFERENCES ops.pipeline_run(run_id),
    file_id         BIGINT REFERENCES ops.file_manifest(file_id),
    rule_code       TEXT NOT NULL,
    reason          TEXT NOT NULL,
    source_row      JSONB,
    quarantined_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.lineage (
    lineage_id      BIGSERIAL PRIMARY KEY,
    run_id          BIGINT REFERENCES ops.pipeline_run(run_id),
    source_asset    TEXT NOT NULL,
    target_asset    TEXT NOT NULL,
    transformation  TEXT NOT NULL,
    row_count       BIGINT,
    recorded_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.alert_log (
    alert_id        BIGSERIAL PRIMARY KEY,
    run_id          BIGINT,
    severity        TEXT NOT NULL CHECK (severity IN ('INFO','WARNING','CRITICAL')),
    channel         TEXT NOT NULL DEFAULT 'log',
    source          TEXT,
    message         TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.backup_log (
    backup_id       BIGSERIAL PRIMARY KEY,
    run_id          BIGINT,
    backup_type     TEXT NOT NULL CHECK (backup_type IN ('database','bronze')),
    file_path       TEXT NOT NULL,
    sha256          CHAR(64),
    size_bytes      BIGINT,
    status          TEXT NOT NULL CHECK (status IN ('CREATED','VERIFIED','FAILED','PURGED')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    verified_at     TIMESTAMPTZ,
    restore_seconds NUMERIC(10,2),
    note            TEXT
);

CREATE TABLE IF NOT EXISTS ops.data_dictionary (
    table_schema    TEXT NOT NULL,
    table_name      TEXT NOT NULL,
    column_name     TEXT NOT NULL,
    data_type       TEXT,
    description     TEXT,
    business_owner  TEXT,
    PRIMARY KEY (table_schema, table_name, column_name)
);

-- Pantauan cepat kesehatan pipeline (dipakai dashboard "Data Health")
CREATE OR REPLACE VIEW ops.v_run_summary AS
SELECT r.run_id, r.dag_run_id, r.logical_date, r.trigger_type, r.status,
       r.started_at, r.finished_at,
       EXTRACT(EPOCH FROM (r.finished_at - r.started_at))::numeric(12,2) AS duration_s,
       r.rows_ingested, r.rows_loaded,
       (SELECT count(*) FROM ops.task_log t WHERE t.run_id = r.run_id AND t.status = 'FAILED') AS failed_tasks,
       (SELECT count(*) FROM ops.dq_result d WHERE d.run_id = r.run_id AND d.status = 'FAIL') AS dq_fail,
       r.message
FROM ops.pipeline_run r;
