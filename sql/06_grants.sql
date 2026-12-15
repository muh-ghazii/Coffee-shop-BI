-- =====================================================================
-- 06_grants.sql : Role-Based Access Control (least privilege)
--   {etl_user} : menulis ops, stg, dw; membaca semua  (pipeline ETL)
--   {ml_user}  : membaca dw/mart, menulis ml           (training model)
--   {bi_reader}: hanya SELECT pada mart, ml, ops view  (dashboard)
-- Nama role disubstitusi oleh init_db.py dari .env; password tidak ada di berkas ini.
-- =====================================================================
REVOKE ALL ON SCHEMA public FROM PUBLIC;

GRANT USAGE, CREATE ON SCHEMA ops, stg, dw, mart TO {etl_user};
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA ops, stg, dw TO {etl_user};
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA ops, stg, dw TO {etl_user};
GRANT USAGE ON SCHEMA ml TO {etl_user};
GRANT SELECT ON ALL TABLES IN SCHEMA ml, mart TO {etl_user};

GRANT USAGE ON SCHEMA dw, mart, ops TO {ml_user};
GRANT SELECT ON ALL TABLES IN SCHEMA dw, mart TO {ml_user};
GRANT INSERT ON ops.alert_log, ops.task_log TO {ml_user};
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA ops TO {ml_user};
GRANT USAGE, CREATE ON SCHEMA ml TO {ml_user};
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA ml TO {ml_user};
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA ml TO {ml_user};

GRANT USAGE ON SCHEMA mart, ml, dw, ops TO {bi_reader};
GRANT SELECT ON ALL TABLES IN SCHEMA mart, ml TO {bi_reader};
GRANT SELECT ON dw.dim_store, dw.dim_product, dw.dim_date, dw.dim_hour TO {bi_reader};
GRANT SELECT ON ops.v_run_summary, ops.dq_result, ops.pipeline_run, ops.task_log TO {bi_reader};
