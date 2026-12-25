-- =====================================================================
-- Staging layer: persistent audit and data-quality history tables.
-- These are created once and never dropped by the pipeline.
-- AUTO_ID_CACHE: see etl_load_log in sql/raw/00_etl_metadata.sql.
-- =====================================================================

-- One row per staging build.
CREATE TABLE IF NOT EXISTS {{staging}}.staging_run_log (
    run_id              BIGINT UNSIGNED  NOT NULL AUTO_INCREMENT,
    is_synthetic        TINYINT(1)       NOT NULL,
    raw_load_ids        JSON             NOT NULL COMMENT 'table -> raw load_id used',
    status              ENUM('running', 'succeeded', 'failed') NOT NULL,
    message             VARCHAR(1000)    NULL,
    started_at_utc      DATETIME(6)      NOT NULL,
    finished_at_utc     DATETIME(6)      NULL,
    PRIMARY KEY (run_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  /*T![auto_id_cache] AUTO_ID_CACHE = 1 */
  COMMENT = 'History of staging builds';

-- Row-count reconciliation per table and run:
--   raw_rows = staged_rows + exact_duplicates_removed + quarantined_rows
CREATE TABLE IF NOT EXISTS {{staging}}.staging_table_stats (
    run_id                   BIGINT UNSIGNED NOT NULL,
    table_name               VARCHAR(64)     NOT NULL,
    raw_load_id              BIGINT UNSIGNED NOT NULL,
    raw_rows                 INT UNSIGNED    NOT NULL,
    exact_duplicates_removed INT UNSIGNED    NOT NULL,
    quarantined_rows         INT UNSIGNED    NOT NULL,
    staged_rows              INT UNSIGNED    NOT NULL,
    PRIMARY KEY (run_id, table_name),
    CONSTRAINT fk_staging_table_stats_run
        FOREIGN KEY (run_id) REFERENCES {{staging}}.staging_run_log (run_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  COMMENT = 'Raw-to-staging row-count reconciliation';

-- How many values/rows each cleaning rule changed, per table and run.
CREATE TABLE IF NOT EXISTS {{staging}}.cleaning_audit (
    run_id              BIGINT UNSIGNED  NOT NULL,
    table_name          VARCHAR(64)      NOT NULL,
    rule_id             VARCHAR(48)      NOT NULL,
    rows_affected       INT UNSIGNED     NOT NULL,
    PRIMARY KEY (run_id, table_name, rule_id),
    CONSTRAINT fk_cleaning_audit_run
        FOREIGN KEY (run_id) REFERENCES {{staging}}.staging_run_log (run_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  COMMENT = 'Cleaning-rule audit trail';

-- Data-quality runs and individual check results.
CREATE TABLE IF NOT EXISTS {{staging}}.dq_run_log (
    dq_run_id           BIGINT UNSIGNED  NOT NULL AUTO_INCREMENT,
    staging_run_id      BIGINT UNSIGNED  NULL,
    total_checks        INT UNSIGNED     NOT NULL,
    passed              INT UNSIGNED     NOT NULL,
    failed              INT UNSIGNED     NOT NULL,
    warnings            INT UNSIGNED     NOT NULL,
    started_at_utc      DATETIME(6)      NOT NULL,
    finished_at_utc     DATETIME(6)      NOT NULL,
    PRIMARY KEY (dq_run_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  /*T![auto_id_cache] AUTO_ID_CACHE = 1 */
  COMMENT = 'History of data-quality runs';

CREATE TABLE IF NOT EXISTS {{staging}}.dq_check_results (
    dq_run_id           BIGINT UNSIGNED  NOT NULL,
    check_id            VARCHAR(120)     NOT NULL,
    layer               VARCHAR(16)      NOT NULL,
    table_name          VARCHAR(64)      NOT NULL,
    check_type          VARCHAR(32)      NOT NULL,
    severity            ENUM('error', 'warning') NOT NULL,
    status              ENUM('passed', 'failed', 'warning') NOT NULL,
    violations          BIGINT UNSIGNED  NOT NULL,
    description         VARCHAR(500)     NOT NULL,
    PRIMARY KEY (dq_run_id, check_id),
    CONSTRAINT fk_dq_check_results_run
        FOREIGN KEY (dq_run_id) REFERENCES {{staging}}.dq_run_log (dq_run_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  COMMENT = 'Individual data-quality check results';
