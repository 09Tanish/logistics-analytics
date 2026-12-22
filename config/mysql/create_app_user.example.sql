-- =====================================================================
-- create_app_user.example.sql  (TEMPLATE: contains no real password)
--
-- Creates the least-privilege account used by the Python pipeline.
-- Run as a MySQL administrator AFTER sql/setup/01_create_schemas.sql.
-- Requires MySQL 8.0.30 or newer (REVOKE IF EXISTS).
-- Safe to re-run: an existing user keeps its password, and the grants
-- are simply re-applied (e.g. after new schemas were added).
--
-- How to use:
--   1. Copy this file somewhere OUTSIDE the repository, or run it straight
--      from MySQL Workbench without saving your edits.
--   2. Replace <STRONG_PASSWORD> with a strong password.
--   3. Put the same password in your local .env as OLIST_DB_PASSWORD.
--   Never commit a copy of this file that contains a real password.
--
-- Change 'localhost' to '%' only if the pipeline connects from another
-- machine.
-- =====================================================================

CREATE USER IF NOT EXISTS 'olist_app'@'localhost' IDENTIFIED BY '<STRONG_PASSWORD>';

-- Raw layer: INSERT-ONLY. The pipeline appends new loads and audit rows but
-- can never UPDATE, DELETE, TRUNCATE, ALTER or DROP raw source records.
-- Raw tables are created and migrated by the administrator account
-- (config/mysql/create_admin_user.example.sql, then `olist-admin migrate`).
-- REVOKE IF EXISTS (MySQL 8.0.30+) removes the broader grants of earlier
-- versions of this template, so re-running it tightens an existing install.
REVOKE IF EXISTS ALL PRIVILEGES ON olist_raw.* FROM 'olist_app'@'localhost';
GRANT SELECT, INSERT ON olist_raw.* TO 'olist_app'@'localhost';

-- Staging and warehouse are rebuilt by every run, so the pipeline owns them.
-- It has no global privileges and cannot create or drop schemas.
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_staging.* TO 'olist_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_warehouse.* TO 'olist_app'@'localhost';

-- Test / synthetic schemas (pytest and `--schema-prefix olist_test`).
-- The test raw schema is also INSERT-only for data (no UPDATE / DELETE /
-- ALTER), so the tests exercise the same ingestion rights as production. It
-- additionally allows CREATE / DROP / REFERENCES so the disposable test
-- tables can be reset.
REVOKE IF EXISTS ALL PRIVILEGES ON olist_test_raw.* FROM 'olist_app'@'localhost';
GRANT SELECT, INSERT, CREATE, DROP, REFERENCES ON olist_test_raw.* TO 'olist_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_test_staging.* TO 'olist_app'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_test_warehouse.* TO 'olist_app'@'localhost';

-- Optional: a read-only account for Power BI (recommended).
-- CREATE USER IF NOT EXISTS 'olist_bi'@'localhost' IDENTIFIED BY '<ANOTHER_PASSWORD>';
-- GRANT SELECT, SHOW VIEW ON olist_warehouse.* TO 'olist_bi'@'localhost';
