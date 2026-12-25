-- =====================================================================
-- Raw layer: ingestion audit tables (persistent, never dropped by the
-- pipeline). {{raw}} is replaced with the configured raw schema name.
-- =====================================================================

-- One row per attempt to load one source file. The newest one has the highest
-- number, also if several TiDB servers share the work: they number their rows
-- independently without AUTO_ID_CACHE = 1. For MySQL that option is a comment.
CREATE TABLE IF NOT EXISTS {{raw}}.etl_load_log (
    load_id             BIGINT UNSIGNED  NOT NULL AUTO_INCREMENT,
    table_name          VARCHAR(64)      NOT NULL,
    file_name           VARCHAR(255)     NOT NULL,
    file_sha256         CHAR(64)         NOT NULL,
    file_size_bytes     BIGINT UNSIGNED  NOT NULL,
    is_synthetic        TINYINT(1)       NOT NULL,
    rows_read           INT UNSIGNED     NOT NULL DEFAULT 0,
    rows_loaded         INT UNSIGNED     NOT NULL DEFAULT 0,
    rows_rejected       INT UNSIGNED     NOT NULL DEFAULT 0,
    status              ENUM('running', 'succeeded', 'failed', 'skipped') NOT NULL,
    message             VARCHAR(1000)    NULL,
    started_at_utc      DATETIME(6)      NOT NULL,
    finished_at_utc     DATETIME(6)      NULL,
    PRIMARY KEY (load_id),
    KEY ix_etl_load_log_table_status (table_name, status),
    KEY ix_etl_load_log_table_sha (table_name, file_sha256)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  /*T![auto_id_cache] AUTO_ID_CACHE = 1 */
  COMMENT = 'Audit trail of every raw-layer load attempt';

-- Source records that could not be loaded (wrong field count, bad bytes...).
CREATE TABLE IF NOT EXISTS {{raw}}.etl_load_rejects (
    load_id             BIGINT UNSIGNED  NOT NULL,
    record_number       INT UNSIGNED     NOT NULL,
    line_number         INT UNSIGNED     NOT NULL,
    reason              VARCHAR(500)     NOT NULL,
    raw_text            MEDIUMTEXT       NOT NULL,
    PRIMARY KEY (load_id, record_number),
    CONSTRAINT fk_etl_load_rejects_load
        FOREIGN KEY (load_id) REFERENCES {{raw}}.etl_load_log (load_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  COMMENT = 'Rejected source records with reason and line number';
