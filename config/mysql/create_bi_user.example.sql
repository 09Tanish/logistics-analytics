-- =====================================================================
-- create_bi_user.example.sql  (TEMPLATE: contains no real password)
--
-- OPTIONAL. Creates the READ-ONLY account for dashboards and reports. It can
-- read the star schema and the KPI views, and nothing else: no raw or staging
-- data, no writes, no schema changes.
-- Run as a MySQL administrator AFTER sql/setup/01_create_schemas.sql.
-- Safe to re-run: an existing user keeps its password, but loses every other
-- right.
--
-- How to use:
--   1. Copy this file somewhere OUTSIDE the repository, or run it straight
--      from MySQL Workbench without saving your edits.
--   2. Replace <BI_PASSWORD> with a strong password of its own.
--   Never commit a copy of this file that contains a real password.
--
-- Change 'localhost' to '%' only if the dashboard tool connects from another
-- machine.
-- =====================================================================

CREATE USER IF NOT EXISTS 'olist_bi'@'localhost' IDENTIFIED BY '<BI_PASSWORD>';
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'olist_bi'@'localhost';

GRANT SELECT, SHOW VIEW ON olist_warehouse.* TO 'olist_bi'@'localhost';

-- The same for the synthetic data, so the tests can check this account.
GRANT SELECT, SHOW VIEW ON olist_test_warehouse.* TO 'olist_bi'@'localhost';
