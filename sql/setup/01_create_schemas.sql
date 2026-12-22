-- =====================================================================
-- 01_create_schemas.sql
-- Creates the project schemas. Run ONCE as a MySQL administrator
-- (e.g. root in MySQL Workbench on Windows). Safe to re-run.
--
-- Main pipeline (real Olist data, local machine):
--   olist_raw        : source CSV values loaded as-is + load audit
--   olist_staging    : cleaned, typed, standardised data + cleaning audit
--   olist_warehouse  : analytics-ready star schema (facts and dimensions)
--
-- Isolated copy for automated tests and SYNTHETIC sample runs, so that
-- test data can never mix with the real data above:
--   olist_test_raw, olist_test_staging, olist_test_warehouse
--
-- If you change the schema names in .env, change them here too.
-- Requires MySQL 8.0+. utf8mb4 is needed for Portuguese review text.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS olist_raw
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS olist_staging
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS olist_warehouse
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE DATABASE IF NOT EXISTS olist_test_raw
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS olist_test_staging
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE IF NOT EXISTS olist_test_warehouse
    CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
