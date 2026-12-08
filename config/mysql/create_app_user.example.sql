-- =====================================================================
-- create_app_user.example.sql  (TEMPLATE: contains no real password)
--
-- Creates the least-privilege account used by the Python pipeline and
-- Power BI. Run ONCE as a MySQL administrator AFTER
-- sql/setup/01_create_schemas.sql.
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

-- The pipeline creates, reloads and indexes its own tables and views
-- inside the two project schemas only. It gets no global privileges.
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_raw.* TO 'olist_app'@'localhost';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX,
      CREATE VIEW, SHOW VIEW, CREATE TEMPORARY TABLES, REFERENCES
    ON olist_dw.* TO 'olist_app'@'localhost';

-- Optional: a read-only account for Power BI (recommended).
-- CREATE USER IF NOT EXISTS 'olist_bi'@'localhost' IDENTIFIED BY '<ANOTHER_PASSWORD>';
-- GRANT SELECT, SHOW VIEW ON olist_dw.* TO 'olist_bi'@'localhost';
