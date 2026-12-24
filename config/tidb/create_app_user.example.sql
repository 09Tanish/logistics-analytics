-- =====================================================================
-- create_app_user.example.sql for TiDB  (TEMPLATE: no real password)
--
-- Same account and same rights as config/mysql/create_app_user.example.sql;
-- a unit test keeps the two files in step. TiDB needs its own file because
-- it has no REVOKE IF EXISTS, which the MySQL template uses to remove the
-- broader grants of an existing account.
--
-- Run as a TiDB administrator AFTER sql/setup/01_create_schemas.sql.
--
-- For a NEW account only. CREATE USER has no IF NOT EXISTS on purpose: if
-- the account exists, the script stops there, so older and broader grants
-- can never survive unnoticed. Do not run it with `mysql --force`. To change
-- an existing account, drop the user first (this deletes no data).
--
-- How to use:
--   1. Copy this file somewhere OUTSIDE the repository.
--   2. Replace <STRONG_PASSWORD> with a strong password and put the same
--      password in your local .env as OLIST_DB_PASSWORD.
--   3. On TiDB Cloud Starter, put your cluster's user prefix in front of the
--      name ('<PREFIX>.olist_app') and use that full name as OLIST_DB_USER.
--   4. Afterwards run `olist-admin check-permissions`.
--   Never commit a copy of this file that contains a real password.
-- =====================================================================

CREATE USER 'olist_app'@'%' IDENTIFIED BY '<STRONG_PASSWORD>';

-- Raw layer: INSERT-ONLY (no UPDATE, DELETE, TRUNCATE, ALTER or DROP).
GRANT SELECT, INSERT ON olist_raw.* TO 'olist_app'@'%';

-- Staging and warehouse are rebuilt by every run, so the pipeline owns them.
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_staging.* TO 'olist_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_warehouse.* TO 'olist_app'@'%';

-- Test / synthetic schemas. The test raw schema is INSERT-only for data too;
-- CREATE / DROP / REFERENCES let the tests reset their disposable tables.
GRANT SELECT, INSERT, CREATE, DROP, REFERENCES ON olist_test_raw.* TO 'olist_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_test_staging.* TO 'olist_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_test_warehouse.* TO 'olist_app'@'%';
