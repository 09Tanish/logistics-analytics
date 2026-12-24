-- =====================================================================
-- create_bi_user.example.sql for TiDB  (TEMPLATE: no real password)
--
-- OPTIONAL. Same read-only account and same rights as
-- config/mysql/create_bi_user.example.sql; a unit test keeps the two files in
-- step. TiDB needs its own file because REVOKE ALL PRIVILEGES ... FROM a user
-- reports success there but leaves schema and table rights in place.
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
--   2. Replace <BI_PASSWORD> with a strong password of its own.
--   3. On TiDB Cloud Starter, put your cluster's user prefix in front of the
--      name ('<PREFIX>.olist_bi').
--   Never commit a copy of this file that contains a real password.
-- =====================================================================

CREATE USER 'olist_bi'@'%' IDENTIFIED BY '<BI_PASSWORD>';

GRANT SELECT, SHOW VIEW ON olist_warehouse.* TO 'olist_bi'@'%';

-- The same for the synthetic data, so the tests can check this account.
GRANT SELECT, SHOW VIEW ON olist_test_warehouse.* TO 'olist_bi'@'%';
