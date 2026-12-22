-- =====================================================================
-- create_admin_user.example.sql  (TEMPLATE: contains no real password)
--
-- Creates the ADMINISTRATOR account for schema set-up and migrations
-- (`olist-admin migrate`): creating raw tables, converting collations and
-- other DDL the regular pipeline user is not allowed to run.
--
-- Run as a MySQL administrator (root) AFTER sql/setup/01_create_schemas.sql.
-- Safe to re-run.
--
-- * Never use this account for the regular pipeline (`olist-pipeline`).
-- * Prefer typing its password when `olist-admin` prompts for it. Only a
--   disposable development database may keep it in .env as
--   OLIST_DB_ADMIN_PASSWORD. Never commit it.
-- * You can also use root instead: set OLIST_DB_ADMIN_USER=root.
-- =====================================================================

CREATE USER IF NOT EXISTS 'olist_admin'@'localhost' IDENTIFIED BY '<ADMIN_PASSWORD>';

-- Full table-level control inside the six project schemas only. No global
-- privileges, no access to other databases, no GRANT OPTION.
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, REFERENCES,
      CREATE VIEW, SHOW VIEW
    ON olist_raw.* TO 'olist_admin'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, REFERENCES,
      CREATE VIEW, SHOW VIEW
    ON olist_staging.* TO 'olist_admin'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, REFERENCES,
      CREATE VIEW, SHOW VIEW
    ON olist_warehouse.* TO 'olist_admin'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, REFERENCES,
      CREATE VIEW, SHOW VIEW
    ON olist_test_raw.* TO 'olist_admin'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, REFERENCES,
      CREATE VIEW, SHOW VIEW
    ON olist_test_staging.* TO 'olist_admin'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, REFERENCES,
      CREATE VIEW, SHOW VIEW
    ON olist_test_warehouse.* TO 'olist_admin'@'localhost';
