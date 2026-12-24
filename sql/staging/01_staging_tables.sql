-- =====================================================================
-- Staging layer: cleaned, typed and standardised tables.
-- Rebuilt in full by every staging run from the latest successful raw
-- loads (the raw layer itself is never modified). Child tables are dropped
-- first, parents created first.
--
-- Conventions
--   * Hash identifiers: CHAR(32) ASCII, binary collation (exact match).
--   * Zip prefixes: CHAR(5) ASCII strings, so leading zeros are kept.
--   * Timestamps: DATETIME (local Brazil time, as in the source; no TZ).
--   * Date-only source values (estimated delivery, review creation): DATE.
--   * Money: DECIMAL(10,2). Coordinates: DOUBLE.
--   * Text: utf8mb4_0900_bin (compares code points), so that standardised
--     values compare exactly; keys use ascii_bin. MySQL 8 and TiDB both have
--     it, whereas TiDB has no utf8mb4_0900_as_cs.
--   * CHECK constraints: TiDB ignores them unless the administrator sets
--     tidb_enable_check_constraint = ON. The pipeline warns when they are
--     missing.
--   * _record_number: data-record number in the source file (lineage).
-- =====================================================================

DROP TABLE IF EXISTS {{staging}}.order_reviews;
DROP TABLE IF EXISTS {{staging}}.order_payments;
DROP TABLE IF EXISTS {{staging}}.order_items;
DROP TABLE IF EXISTS {{staging}}.orders;
DROP TABLE IF EXISTS {{staging}}.products;
DROP TABLE IF EXISTS {{staging}}.sellers;
DROP TABLE IF EXISTS {{staging}}.customers;
DROP TABLE IF EXISTS {{staging}}.zip_code_locations;
DROP TABLE IF EXISTS {{staging}}.geolocation;
DROP TABLE IF EXISTS {{staging}}.category_translation;
DROP TABLE IF EXISTS {{staging}}.record_issues;
DROP TABLE IF EXISTS {{staging}}.quarantine;
DROP TABLE IF EXISTS {{staging}}.duplicate_groups;

CREATE TABLE {{staging}}.category_translation (
    product_category_name          VARCHAR(64)  NOT NULL,
    product_category_name_english  VARCHAR(64)  NOT NULL,
    is_supplemental                TINYINT(1)   NOT NULL DEFAULT 0
        COMMENT '1 = added by the pipeline, not in the source file',
    _record_number                 INT UNSIGNED NULL,
    PRIMARY KEY (product_category_name)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin;

CREATE TABLE {{staging}}.geolocation (
    _record_number               INT UNSIGNED NOT NULL,
    geolocation_zip_code_prefix  CHAR(5) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    geolocation_lat              DOUBLE       NOT NULL,
    geolocation_lng              DOUBLE       NOT NULL,
    geolocation_city             VARCHAR(64)  NULL,
    geolocation_state            CHAR(2) CHARACTER SET ascii COLLATE ascii_bin NULL,
    is_within_brazil             TINYINT(1)   NOT NULL,
    PRIMARY KEY (_record_number),
    KEY ix_geolocation_zip (geolocation_zip_code_prefix),
    CONSTRAINT ck_geolocation_zip CHECK (geolocation_zip_code_prefix REGEXP '^[0-9]{5}$'),
    CONSTRAINT ck_geolocation_lat CHECK (geolocation_lat BETWEEN -90 AND 90),
    CONSTRAINT ck_geolocation_lng CHECK (geolocation_lng BETWEEN -180 AND 180)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin
  COMMENT = 'Geolocation samples after exact-duplicate removal';

CREATE TABLE {{staging}}.zip_code_locations (
    zip_code_prefix  CHAR(5) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    latitude         DOUBLE       NOT NULL COMMENT 'median of in-Brazil samples',
    longitude        DOUBLE       NOT NULL COMMENT 'median of in-Brazil samples',
    city             VARCHAR(64)  NULL     COMMENT 'most frequent city',
    state            CHAR(2) CHARACTER SET ascii COLLATE ascii_bin NULL,
    sample_count     INT UNSIGNED NOT NULL,
    PRIMARY KEY (zip_code_prefix)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin
  COMMENT = 'One representative location per zip prefix (derived)';

CREATE TABLE {{staging}}.customers (
    customer_id               CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    customer_unique_id        CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    customer_zip_code_prefix  CHAR(5)  CHARACTER SET ascii COLLATE ascii_bin NULL,
    customer_city             VARCHAR(64) NULL,
    customer_state            CHAR(2)  CHARACTER SET ascii COLLATE ascii_bin NULL,
    _record_number            INT UNSIGNED NOT NULL,
    PRIMARY KEY (customer_id),
    KEY ix_customers_unique_id (customer_unique_id),
    KEY ix_customers_zip (customer_zip_code_prefix),
    CONSTRAINT ck_customers_zip CHECK (customer_zip_code_prefix REGEXP '^[0-9]{5}$')
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin
  COMMENT = 'One row per customer_id (Olist issues one per order)';

CREATE TABLE {{staging}}.sellers (
    seller_id               CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    seller_zip_code_prefix  CHAR(5)  CHARACTER SET ascii COLLATE ascii_bin NULL,
    seller_city             VARCHAR(64) NULL,
    seller_state            CHAR(2)  CHARACTER SET ascii COLLATE ascii_bin NULL,
    _record_number          INT UNSIGNED NOT NULL,
    PRIMARY KEY (seller_id),
    KEY ix_sellers_zip (seller_zip_code_prefix),
    CONSTRAINT ck_sellers_zip CHECK (seller_zip_code_prefix REGEXP '^[0-9]{5}$')
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin;

CREATE TABLE {{staging}}.products (
    product_id                     CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    product_category_name          VARCHAR(64)       NULL,
    product_category_name_english  VARCHAR(64)       NULL,
    product_name_length            SMALLINT UNSIGNED NULL COMMENT 'source: product_name_lenght',
    product_description_length     SMALLINT UNSIGNED NULL COMMENT 'source: product_description_lenght',
    product_photos_qty             SMALLINT UNSIGNED NULL,
    product_weight_g               INT UNSIGNED      NULL,
    product_length_cm              SMALLINT UNSIGNED NULL,
    product_height_cm              SMALLINT UNSIGNED NULL,
    product_width_cm               SMALLINT UNSIGNED NULL,
    _record_number                 INT UNSIGNED      NOT NULL,
    PRIMARY KEY (product_id),
    KEY ix_products_category (product_category_name)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin;

CREATE TABLE {{staging}}.orders (
    order_id                       CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    customer_id                    CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    order_status                   VARCHAR(16)  NOT NULL,
    order_purchase_timestamp       DATETIME     NOT NULL,
    order_approved_at              DATETIME     NULL,
    order_delivered_carrier_date   DATETIME     NULL,
    order_delivered_customer_date  DATETIME     NULL,
    order_estimated_delivery_date  DATE         NOT NULL,
    _record_number                 INT UNSIGNED NOT NULL,
    PRIMARY KEY (order_id),
    KEY ix_orders_customer (customer_id),
    KEY ix_orders_status (order_status),
    KEY ix_orders_purchase (order_purchase_timestamp),
    CONSTRAINT fk_orders_customer
        FOREIGN KEY (customer_id) REFERENCES {{staging}}.customers (customer_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin;

CREATE TABLE {{staging}}.order_items (
    order_id             CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    order_item_id        SMALLINT UNSIGNED NOT NULL COMMENT 'item sequence within the order',
    product_id           CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    seller_id            CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    shipping_limit_date  DATETIME          NOT NULL,
    price                DECIMAL(10, 2)    NOT NULL,
    freight_value        DECIMAL(10, 2)    NOT NULL,
    _record_number       INT UNSIGNED      NOT NULL,
    PRIMARY KEY (order_id, order_item_id),
    KEY ix_order_items_product (product_id),
    KEY ix_order_items_seller (seller_id),
    CONSTRAINT ck_order_items_price CHECK (price >= 0),
    CONSTRAINT ck_order_items_freight CHECK (freight_value >= 0),
    CONSTRAINT fk_order_items_order
        FOREIGN KEY (order_id) REFERENCES {{staging}}.orders (order_id),
    CONSTRAINT fk_order_items_product
        FOREIGN KEY (product_id) REFERENCES {{staging}}.products (product_id),
    CONSTRAINT fk_order_items_seller
        FOREIGN KEY (seller_id) REFERENCES {{staging}}.sellers (seller_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin
  COMMENT = 'Many items per order';

CREATE TABLE {{staging}}.order_payments (
    order_id              CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    payment_sequential    SMALLINT UNSIGNED NOT NULL,
    payment_type          VARCHAR(16)       NOT NULL,
    payment_installments  SMALLINT UNSIGNED NOT NULL,
    payment_value         DECIMAL(10, 2)    NOT NULL,
    _record_number        INT UNSIGNED      NOT NULL,
    PRIMARY KEY (order_id, payment_sequential),
    KEY ix_order_payments_type (payment_type),
    CONSTRAINT ck_order_payments_value CHECK (payment_value >= 0),
    CONSTRAINT fk_order_payments_order
        FOREIGN KEY (order_id) REFERENCES {{staging}}.orders (order_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin
  COMMENT = 'Many payments per order';

CREATE TABLE {{staging}}.order_reviews (
    review_id                CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    order_id                 CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    review_score             TINYINT UNSIGNED NOT NULL,
    review_comment_title     VARCHAR(255)     NULL,
    review_comment_message   TEXT             NULL,
    review_creation_date     DATE             NOT NULL,
    review_answer_timestamp  DATETIME         NOT NULL,
    _record_number           INT UNSIGNED     NOT NULL,
    PRIMARY KEY (review_id, order_id) COMMENT 'review_id alone is not unique',
    KEY ix_order_reviews_order (order_id),
    CONSTRAINT ck_order_reviews_score CHECK (review_score BETWEEN 1 AND 5),
    CONSTRAINT fk_order_reviews_order
        FOREIGN KEY (order_id) REFERENCES {{staging}}.orders (order_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin
  COMMENT = 'Many reviews per order; one review_id can cover several orders';

-- Records kept in staging but flagged by a cleaning rule (current run).
-- Every issue traces to one raw source record:
--   {{raw}}.<source_table> WHERE _load_id = raw_load_id
--                          AND _record_number = source_record_number
-- record_origin 'source'  : the flagged record was read from source_table
--                            (source_table = table_name).
-- record_origin 'pipeline': the flagged row was ADDED by the pipeline (a
--   supplemental category translation). source_table is the raw table whose
--   records required it (products) and source_record_number the first of
--   those records; all of them are the products rows of that load whose
--   category equals record_key (see docs/CLEANING_RULES.md).
CREATE TABLE {{staging}}.record_issues (
    issue_id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    run_id                BIGINT UNSIGNED NOT NULL,
    table_name            VARCHAR(64)     NOT NULL,
    record_key            VARCHAR(100)    NOT NULL,
    column_name           VARCHAR(64)     NULL,
    rule_id               VARCHAR(48)     NOT NULL,
    severity              ENUM('error', 'warning', 'info') NOT NULL,
    observed_value        VARCHAR(255)    NULL,
    action                VARCHAR(255)    NOT NULL,
    record_origin         ENUM('source', 'pipeline') NOT NULL,
    source_table          VARCHAR(64)     NOT NULL,
    raw_load_id           BIGINT UNSIGNED NOT NULL,
    source_file           VARCHAR(255)    NOT NULL,
    source_record_number  INT UNSIGNED    NOT NULL,
    description           VARCHAR(500)    NOT NULL,
    PRIMARY KEY (issue_id),
    KEY ix_record_issues_rule (table_name, rule_id),
    KEY ix_record_issues_source (source_table, raw_load_id, source_record_number),
    CONSTRAINT ck_record_issues_origin CHECK (
        (record_origin = 'source' AND source_table = table_name)
        OR (record_origin = 'pipeline' AND source_table <> table_name)
    )
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin;

-- Records that could not be staged (current run), with raw values as JSON.
CREATE TABLE {{staging}}.quarantine (
    quarantine_id    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    run_id           BIGINT UNSIGNED NOT NULL,
    table_name       VARCHAR(64)     NOT NULL,
    raw_load_id      BIGINT UNSIGNED NOT NULL,
    record_number    INT UNSIGNED    NOT NULL,
    rule_id          VARCHAR(48)     NOT NULL,
    reason           VARCHAR(500)    NOT NULL,
    record_json      JSON            NOT NULL,
    PRIMARY KEY (quarantine_id),
    KEY ix_quarantine_rule (table_name, rule_id)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin;

-- Exact duplicate raw records removed by the latest staging run: one row
-- per group of raw records identical in every source column. Stores record
-- positions and a hash only, never the values (they stay in the raw layer):
--   survivor : {{raw}}.<table_name> WHERE _load_id = raw_load_id
--              AND _record_number = survivor_record_number   (kept in staging)
--   removed  : the same table with _record_number IN removed_record_numbers
-- row_hash = SHA2(CAST(JSON_ARRAY(<source columns in file order>)
--                 AS CHAR CHARACTER SET utf8mb4), 256),
-- so every group can be recomputed from the raw layer (GROUP BY that hash;
-- see docs/CLEANING_RULES.md).
CREATE TABLE {{staging}}.duplicate_groups (
    group_id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    run_id                  BIGINT UNSIGNED NOT NULL,
    table_name              VARCHAR(64)     NOT NULL,
    raw_load_id             BIGINT UNSIGNED NOT NULL,
    source_file             VARCHAR(255)    NOT NULL,
    row_hash                CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    copies_in_source        INT UNSIGNED    NOT NULL,
    copies_removed          INT UNSIGNED    NOT NULL,
    survivor_record_number  INT UNSIGNED    NOT NULL,
    removed_record_numbers  JSON            NOT NULL,
    PRIMARY KEY (group_id),
    UNIQUE KEY uq_duplicate_groups_hash (table_name, row_hash),
    UNIQUE KEY uq_duplicate_groups_survivor (table_name, survivor_record_number),
    CONSTRAINT ck_duplicate_groups_copies CHECK (
        copies_removed >= 1 AND copies_in_source = copies_removed + 1
    )
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_bin
  COMMENT = 'Exact duplicate groups removed from staging (latest run)';
