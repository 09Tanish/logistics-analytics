-- =====================================================================
-- setup_cloud.example.sql for TiDB Cloud Starter  (TEMPLATE: no real password)
--
-- Everything that a cloud copy of the SYNTHETIC sample needs: three schemas
-- and two accounts. It has no schemas for the original data, on purpose.
-- docs/CLOUD_DATABASE.md explains every step.
--
-- Replace these everywhere before you run it:
--   <PREFIX>        the part before the dot in the user name that TiDB Cloud
--                   shows under "Connect"
--   <APP_PASSWORD>  password of the pipeline account
--   <BI_PASSWORD>   a different password for the read-only account
-- TiDB Cloud wants at least 8 characters with an upper-case letter, a
-- lower-case letter, a digit and a special character. Leave out ' \ and ;
-- Never commit a copy of this file that contains a real password.
--
-- For NEW accounts only: if one of them exists, the script stops there, so
-- older and broader grants can never survive unnoticed. To start again, run
--   DROP USER '<PREFIX>.olist_app'@'%', '<PREFIX>.olist_bi'@'%';
-- =====================================================================

CREATE DATABASE IF NOT EXISTS olist_test_raw
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS olist_test_staging
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS olist_test_warehouse
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

-- One statement for both: a password that is refused creates neither account.
CREATE USER '<PREFIX>.olist_app'@'%' IDENTIFIED BY '<APP_PASSWORD>',
            '<PREFIX>.olist_bi'@'%' IDENTIFIED BY '<BI_PASSWORD>';

-- Raw layer: INSERT-ONLY (no UPDATE, DELETE, TRUNCATE, ALTER or DROP). The
-- pipeline creates the raw tables on its first run, which needs CREATE and
-- REFERENCES.
GRANT SELECT, INSERT, CREATE, REFERENCES ON olist_test_raw.* TO '<PREFIX>.olist_app'@'%';

-- Staging and warehouse are rebuilt by every run, so the pipeline owns them.
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_test_staging.* TO '<PREFIX>.olist_app'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_test_warehouse.* TO '<PREFIX>.olist_app'@'%';

-- Dashboards and reports read the warehouse and nothing else.
GRANT SELECT, SHOW VIEW ON olist_test_warehouse.* TO '<PREFIX>.olist_bi'@'%';

-- Off by default in TiDB. Must be on before the first pipeline run.
SET GLOBAL tidb_enable_check_constraint = ON;
