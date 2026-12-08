-- =====================================================================
-- 01_create_schemas.sql
-- Creates the two project schemas. Run ONCE as a MySQL administrator
-- (e.g. root in MySQL Workbench on Windows).
--
--   olist_raw : staging layer, one table per source CSV (loaded as-is)
--   olist_dw  : analytics warehouse (star schema + reporting views)
--
-- If you change OLIST_DB_RAW_SCHEMA / OLIST_DB_DW_SCHEMA in .env, change
-- the names here too.
-- Requires MySQL 8.0+. utf8mb4 is needed for Portuguese text in reviews.
-- =====================================================================

CREATE DATABASE IF NOT EXISTS olist_raw
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_0900_ai_ci;

CREATE DATABASE IF NOT EXISTS olist_dw
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_0900_ai_ci;
