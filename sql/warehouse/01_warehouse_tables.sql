-- =====================================================================
-- Warehouse layer: analytics-ready star schema (rebuilt from staging).
-- See docs/DIMENSIONAL_MODEL.md for grains, keys and cardinalities.
--
-- Conventions
--   * dim_* : one row per entity, surrogate INT key + unique natural key.
--   * fact_*: explicit grain; foreign keys to dimensions.
--   * date keys: INT yyyymmdd referencing dim_date. NULL = date unknown
--     (e.g. an order that was never delivered).
-- =====================================================================

-- The KPI views go first and 04_kpi_views.sql creates them again last. They
-- are therefore missing, not partly filled, while a build runs or after it fails.
DROP VIEW IF EXISTS
    {{warehouse}}.kpi_overview,
    {{warehouse}}.kpi_by_month,
    {{warehouse}}.kpi_by_customer_state,
    {{warehouse}}.kpi_delivery_stages_by_month,
    {{warehouse}}.kpi_by_route,
    {{warehouse}}.kpi_by_seller,
    {{warehouse}}.kpi_by_category,
    {{warehouse}}.kpi_by_delivery_result,
    {{warehouse}}.kpi_by_payment_type,
    {{warehouse}}.kpi_by_order_status,
    {{warehouse}}.detail_orders,
    {{warehouse}}.detail_items,
    {{warehouse}}.detail_payments,
    {{warehouse}}.order_measures;

DROP TABLE IF EXISTS {{warehouse}}.fact_reviews;
DROP TABLE IF EXISTS {{warehouse}}.fact_payments;
DROP TABLE IF EXISTS {{warehouse}}.fact_order_items;
DROP TABLE IF EXISTS {{warehouse}}.fact_orders;
DROP TABLE IF EXISTS {{warehouse}}.dim_product;
DROP TABLE IF EXISTS {{warehouse}}.dim_seller;
DROP TABLE IF EXISTS {{warehouse}}.dim_customer;
DROP TABLE IF EXISTS {{warehouse}}.dim_date;

CREATE TABLE {{warehouse}}.dim_date (
    date_key       INT          NOT NULL COMMENT 'yyyymmdd',
    full_date      DATE         NOT NULL,
    year           SMALLINT     NOT NULL,
    quarter        TINYINT      NOT NULL,
    month          TINYINT      NOT NULL,
    month_name     VARCHAR(9)   NOT NULL,
    calendar_month CHAR(7)      NOT NULL COMMENT 'yyyy-mm',
    day_of_month   TINYINT      NOT NULL,
    day_of_week    TINYINT      NOT NULL COMMENT '1 = Monday ... 7 = Sunday',
    day_name       VARCHAR(9)   NOT NULL,
    iso_week       TINYINT      NOT NULL,
    is_weekend     TINYINT(1)   NOT NULL,
    PRIMARY KEY (date_key),
    UNIQUE KEY uq_dim_date_full_date (full_date)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  COMMENT = 'Calendar covering every date referenced by the facts';

CREATE TABLE {{warehouse}}.dim_customer (
    customer_key        INT UNSIGNED NOT NULL AUTO_INCREMENT,
    customer_id         CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    customer_unique_id  CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL
        COMMENT 'identifies the person across orders',
    zip_code_prefix     CHAR(5) CHARACTER SET ascii COLLATE ascii_bin NULL,
    city                VARCHAR(64)  NULL,
    state               CHAR(2) CHARACTER SET ascii COLLATE ascii_bin NULL,
    latitude            DOUBLE       NULL COMMENT 'zip-prefix median; NULL if unknown',
    longitude           DOUBLE       NULL,
    PRIMARY KEY (customer_key),
    UNIQUE KEY uq_dim_customer_id (customer_id),
    KEY ix_dim_customer_unique (customer_unique_id),
    KEY ix_dim_customer_state (state)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

CREATE TABLE {{warehouse}}.dim_seller (
    seller_key       INT UNSIGNED NOT NULL AUTO_INCREMENT,
    seller_id        CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    zip_code_prefix  CHAR(5) CHARACTER SET ascii COLLATE ascii_bin NULL,
    city             VARCHAR(64)  NULL,
    state            CHAR(2) CHARACTER SET ascii COLLATE ascii_bin NULL,
    latitude         DOUBLE       NULL,
    longitude        DOUBLE       NULL,
    PRIMARY KEY (seller_key),
    UNIQUE KEY uq_dim_seller_id (seller_id),
    KEY ix_dim_seller_state (state)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

CREATE TABLE {{warehouse}}.dim_product (
    product_key               INT UNSIGNED NOT NULL AUTO_INCREMENT,
    product_id                CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    category_name             VARCHAR(64)  NOT NULL COMMENT 'Portuguese; ''unknown'' if missing',
    category_name_english     VARCHAR(64)  NOT NULL COMMENT '''unknown'' if missing',
    name_length               SMALLINT UNSIGNED NULL,
    description_length        SMALLINT UNSIGNED NULL,
    photos_qty                SMALLINT UNSIGNED NULL,
    weight_g                  INT UNSIGNED NULL,
    length_cm                 SMALLINT UNSIGNED NULL,
    height_cm                 SMALLINT UNSIGNED NULL,
    width_cm                  SMALLINT UNSIGNED NULL,
    volume_cm3                INT UNSIGNED NULL,
    PRIMARY KEY (product_key),
    UNIQUE KEY uq_dim_product_id (product_id),
    KEY ix_dim_product_category (category_name_english)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- Grain: one row per order.
CREATE TABLE {{warehouse}}.fact_orders (
    order_key                 INT UNSIGNED NOT NULL AUTO_INCREMENT,
    order_id                  CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    customer_key              INT UNSIGNED NOT NULL,
    order_status              VARCHAR(16)  NOT NULL,
    purchase_date_key         INT          NOT NULL,
    approved_date_key         INT          NULL,
    delivered_carrier_date_key INT         NULL,
    delivered_customer_date_key INT        NULL,
    estimated_delivery_date_key INT        NOT NULL,
    purchase_ts               DATETIME     NOT NULL,
    approved_ts               DATETIME     NULL,
    delivered_carrier_ts      DATETIME     NULL,
    delivered_customer_ts     DATETIME     NULL,
    estimated_delivery_date   DATE         NOT NULL,
    item_count                SMALLINT UNSIGNED NOT NULL,
    seller_count              SMALLINT UNSIGNED NOT NULL,
    items_price_total         DECIMAL(12, 2) NOT NULL,
    freight_total             DECIMAL(12, 2) NOT NULL,
    payment_count             SMALLINT UNSIGNED NOT NULL,
    payment_total             DECIMAL(12, 2) NOT NULL,
    review_count              SMALLINT UNSIGNED NOT NULL,
    review_score_avg          DECIMAL(3, 2) NULL,
    is_delivered              TINYINT(1)   NOT NULL
        COMMENT 'status delivered AND delivery date present',
    delivery_days             DECIMAL(7, 2) NULL COMMENT 'purchase -> customer delivery',
    delivery_vs_estimate_days INT          NULL
        COMMENT 'delivery date - estimated date; > 0 means late',
    is_late                   TINYINT(1)   NULL COMMENT 'NULL when not delivered',
    PRIMARY KEY (order_key),
    UNIQUE KEY uq_fact_orders_order_id (order_id),
    KEY ix_fact_orders_customer (customer_key),
    KEY ix_fact_orders_purchase_date (purchase_date_key),
    KEY ix_fact_orders_status (order_status),
    CONSTRAINT fk_fact_orders_customer FOREIGN KEY (customer_key)
        REFERENCES {{warehouse}}.dim_customer (customer_key),
    CONSTRAINT fk_fact_orders_purchase_date FOREIGN KEY (purchase_date_key)
        REFERENCES {{warehouse}}.dim_date (date_key),
    CONSTRAINT fk_fact_orders_approved_date FOREIGN KEY (approved_date_key)
        REFERENCES {{warehouse}}.dim_date (date_key),
    CONSTRAINT fk_fact_orders_carrier_date FOREIGN KEY (delivered_carrier_date_key)
        REFERENCES {{warehouse}}.dim_date (date_key),
    CONSTRAINT fk_fact_orders_delivered_date FOREIGN KEY (delivered_customer_date_key)
        REFERENCES {{warehouse}}.dim_date (date_key),
    CONSTRAINT fk_fact_orders_estimated_date FOREIGN KEY (estimated_delivery_date_key)
        REFERENCES {{warehouse}}.dim_date (date_key)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci
  COMMENT = 'Order header: totals are pre-aggregated per order (no join fan-out)';

-- Grain: one row per item within an order.
CREATE TABLE {{warehouse}}.fact_order_items (
    order_key          INT UNSIGNED      NOT NULL,
    order_item_id      SMALLINT UNSIGNED NOT NULL,
    order_id           CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    product_key        INT UNSIGNED      NOT NULL,
    seller_key         INT UNSIGNED      NOT NULL,
    customer_key       INT UNSIGNED      NOT NULL,
    purchase_date_key  INT               NOT NULL,
    shipping_limit_ts  DATETIME          NOT NULL,
    price              DECIMAL(10, 2)    NOT NULL,
    freight_value      DECIMAL(10, 2)    NOT NULL,
    PRIMARY KEY (order_key, order_item_id),
    KEY ix_fact_items_product (product_key),
    KEY ix_fact_items_seller (seller_key),
    KEY ix_fact_items_customer (customer_key),
    KEY ix_fact_items_purchase_date (purchase_date_key),
    CONSTRAINT fk_fact_items_order FOREIGN KEY (order_key)
        REFERENCES {{warehouse}}.fact_orders (order_key),
    CONSTRAINT fk_fact_items_product FOREIGN KEY (product_key)
        REFERENCES {{warehouse}}.dim_product (product_key),
    CONSTRAINT fk_fact_items_seller FOREIGN KEY (seller_key)
        REFERENCES {{warehouse}}.dim_seller (seller_key),
    CONSTRAINT fk_fact_items_customer FOREIGN KEY (customer_key)
        REFERENCES {{warehouse}}.dim_customer (customer_key),
    CONSTRAINT fk_fact_items_purchase_date FOREIGN KEY (purchase_date_key)
        REFERENCES {{warehouse}}.dim_date (date_key)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- Grain: one row per payment record of an order.
CREATE TABLE {{warehouse}}.fact_payments (
    order_key             INT UNSIGNED      NOT NULL,
    payment_sequential    SMALLINT UNSIGNED NOT NULL,
    order_id              CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    customer_key          INT UNSIGNED      NOT NULL,
    purchase_date_key     INT               NOT NULL,
    payment_type          VARCHAR(16)       NOT NULL,
    payment_installments  SMALLINT UNSIGNED NOT NULL,
    payment_value         DECIMAL(10, 2)    NOT NULL,
    PRIMARY KEY (order_key, payment_sequential),
    KEY ix_fact_payments_type (payment_type),
    KEY ix_fact_payments_purchase_date (purchase_date_key),
    CONSTRAINT fk_fact_payments_order FOREIGN KEY (order_key)
        REFERENCES {{warehouse}}.fact_orders (order_key),
    CONSTRAINT fk_fact_payments_customer FOREIGN KEY (customer_key)
        REFERENCES {{warehouse}}.dim_customer (customer_key),
    CONSTRAINT fk_fact_payments_purchase_date FOREIGN KEY (purchase_date_key)
        REFERENCES {{warehouse}}.dim_date (date_key)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;

-- Grain: one row per (review, order) pair.
CREATE TABLE {{warehouse}}.fact_reviews (
    review_id               CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    order_key               INT UNSIGNED     NOT NULL,
    order_id                CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    customer_key            INT UNSIGNED     NOT NULL,
    review_score            TINYINT UNSIGNED NOT NULL,
    has_title               TINYINT(1)       NOT NULL,
    has_comment             TINYINT(1)       NOT NULL,
    creation_date_key       INT              NOT NULL,
    answer_ts               DATETIME         NOT NULL,
    response_hours          DECIMAL(8, 2)    NULL COMMENT 'creation date -> answer',
    PRIMARY KEY (review_id, order_key),
    KEY ix_fact_reviews_order (order_key),
    KEY ix_fact_reviews_creation_date (creation_date_key),
    CONSTRAINT fk_fact_reviews_order FOREIGN KEY (order_key)
        REFERENCES {{warehouse}}.fact_orders (order_key),
    CONSTRAINT fk_fact_reviews_customer FOREIGN KEY (customer_key)
        REFERENCES {{warehouse}}.dim_customer (customer_key),
    CONSTRAINT fk_fact_reviews_creation_date FOREIGN KEY (creation_date_key)
        REFERENCES {{warehouse}}.dim_date (date_key)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_0900_ai_ci;
