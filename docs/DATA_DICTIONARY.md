# Data dictionary

Column-level reference for the three MySQL layers. Column lists, types,
nullability and keys are generated from `information_schema` after a
pipeline run (synthetic data, `olist_test_*` schemas; the real schemas are
identical). Key: `PRI` primary key, `UNI` unique, `MUL` indexed / foreign key.

Source-file columns are described in [DATASET.md](DATASET.md); cleaning
rules in [CLEANING_RULES.md](CLEANING_RULES.md); the star schema in
[DIMENSIONAL_MODEL.md](DIMENSIONAL_MODEL.md).

Conventions:

- Hash identifiers: `CHAR(32)` ASCII, binary collation (exact match).
- Zip prefixes: `CHAR(5)` strings, so leading zeros are kept (`01037`).
- Timestamps: `DATETIME`, local Brazil time as in the source (no time zone).
- Money: `DECIMAL(10,2)` (`DECIMAL(12,2)` for order totals). Coordinates: `DOUBLE`.
- `_record_number`: the record's number in the source file (lineage back to raw).

## Raw layer (`olist_raw`)

### `etl_load_log`

One row per load attempt of one file. Grain: load attempt. Insert-only: each attempt is written once, complete, with its final `status`: `succeeded`, `failed` or `skipped` (identical file already loaded). `running` is kept in the type only for logs written by earlier versions. `file_sha256` drives idempotency; `is_synthetic` prevents mixing synthetic and real data. The pipeline user may only SELECT and INSERT in the raw schema.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `load_id` | bigint unsigned | no | PRI |  |
| `table_name` | varchar(64) | no | MUL |  |
| `file_name` | varchar(255) | no |  |  |
| `file_sha256` | char(64) | no |  |  |
| `file_size_bytes` | bigint unsigned | no |  |  |
| `is_synthetic` | tinyint(1) | no |  |  |
| `rows_read` | int unsigned | no |  |  |
| `rows_loaded` | int unsigned | no |  |  |
| `rows_rejected` | int unsigned | no |  |  |
| `status` | enum('running','succeeded','failed','skipped') | no |  |  |
| `message` | varchar(1000) | yes |  |  |
| `started_at_utc` | datetime(6) | no |  |  |
| `finished_at_utc` | datetime(6) | yes |  |  |

### `etl_load_rejects`

Malformed source records that were not loaded (wrong field count, invalid UTF-8, value too long, CSV parse error), with the 1-based record and physical line number and the re-serialised raw text (max 2,000 chars). Kept even when the load fails, as evidence.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `load_id` | bigint unsigned | no | PRI |  |
| `record_number` | int unsigned | no | PRI |  |
| `line_number` | int unsigned | no |  |  |
| `reason` | varchar(500) | no |  |  |
| `raw_text` | mediumtext | no |  |  |

### `orders`

**Example of the nine raw tables.** Each raw table has the same columns as its CSV file, in the same order, with the original names (including the `_lenght` typos in `products`). Every value is `VARCHAR(255)` (or `MEDIUMTEXT` for review comments), `NOT NULL`, stored exactly as read; an empty source value is an empty string. Collation `utf8mb4_bin` (exact comparisons).

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `_load_id` | bigint unsigned | no | PRI |  |
| `_record_number` | int unsigned | no | PRI |  |
| `order_id` | varchar(255) | no |  |  |
| `customer_id` | varchar(255) | no |  |  |
| `order_status` | varchar(255) | no |  |  |
| `order_purchase_timestamp` | varchar(255) | no |  |  |
| `order_approved_at` | varchar(255) | no |  |  |
| `order_delivered_carrier_date` | varchar(255) | no |  |  |
| `order_delivered_customer_date` | varchar(255) | no |  |  |
| `order_estimated_delivery_date` | varchar(255) | no |  |  |

## Staging layer (`olist_staging`)

### `category_translation`

Product category names, Portuguese to English. Grain: category. Rows from the source file plus supplemental rows (`is_supplemental = 1`, `_record_number` NULL) for categories that occur in `products` but are missing from the translation file.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `product_category_name` | varchar(64) | no | PRI |  |
| `product_category_name_english` | varchar(64) | no |  |  |
| `is_supplemental` | tinyint(1) | no |  | 1 = added by the pipeline, not in the source file |
| `_record_number` | int unsigned | yes |  |  |

### `geolocation`

Cleaned geolocation points. Grain: one source record (exact duplicates removed). The source has no natural key, so `_record_number` is the key. `is_within_brazil = 0` marks points outside Brazil's bounding box.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `_record_number` | int unsigned | no | PRI |  |
| `geolocation_zip_code_prefix` | char(5) | no | MUL |  |
| `geolocation_lat` | double | no |  |  |
| `geolocation_lng` | double | no |  |  |
| `geolocation_city` | varchar(64) | yes |  |  |
| `geolocation_state` | char(2) | yes |  |  |
| `is_within_brazil` | tinyint(1) | no |  |  |

### `zip_code_locations`

Derived: one representative location per zip prefix, from in-Brazil geolocation points only. Median latitude/longitude; most frequent city and state (ties broken alphabetically).

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `zip_code_prefix` | char(5) | no | PRI |  |
| `latitude` | double | no |  | median of in-Brazil samples |
| `longitude` | double | no |  | median of in-Brazil samples |
| `city` | varchar(64) | yes |  | most frequent city |
| `state` | char(2) | yes |  |  |
| `sample_count` | int unsigned | no |  |  |

### `customers`

Grain: one `customer_id`, i.e. one customer *per order*. `customer_unique_id` identifies the person across orders (one-to-many). City names are lower-cased and accent-free; zip prefixes are 5-character strings.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `customer_id` | char(32) | no | PRI |  |
| `customer_unique_id` | char(32) | no | MUL |  |
| `customer_zip_code_prefix` | char(5) | yes | MUL |  |
| `customer_city` | varchar(64) | yes |  |  |
| `customer_state` | char(2) | yes |  |  |
| `_record_number` | int unsigned | no |  |  |

### `sellers`

Grain: seller.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `seller_id` | char(32) | no | PRI |  |
| `seller_zip_code_prefix` | char(5) | yes | MUL |  |
| `seller_city` | varchar(64) | yes |  |  |
| `seller_state` | char(2) | yes |  |  |
| `_record_number` | int unsigned | no |  |  |

### `products`

Grain: product. Source typos fixed: `product_name_lenght` → `product_name_length`, `product_description_lenght` → `product_description_length`. `product_category_name_english` comes from `category_translation`.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `product_id` | char(32) | no | PRI |  |
| `product_category_name` | varchar(64) | yes | MUL |  |
| `product_category_name_english` | varchar(64) | yes |  |  |
| `product_name_length` | smallint unsigned | yes |  | source: product_name_lenght |
| `product_description_length` | smallint unsigned | yes |  | source: product_description_lenght |
| `product_photos_qty` | smallint unsigned | yes |  |  |
| `product_weight_g` | int unsigned | yes |  |  |
| `product_length_cm` | smallint unsigned | yes |  |  |
| `product_height_cm` | smallint unsigned | yes |  |  |
| `product_width_cm` | smallint unsigned | yes |  |  |
| `_record_number` | int unsigned | no |  |  |

### `orders`

Grain: order. `order_estimated_delivery_date` is a DATE (the source time is always midnight). `customer_id` is indexed but **not** declared unique: the model does not assume one order per customer id.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `order_id` | char(32) | no | PRI |  |
| `customer_id` | char(32) | no | MUL |  |
| `order_status` | varchar(16) | no | MUL |  |
| `order_purchase_timestamp` | datetime | no | MUL |  |
| `order_approved_at` | datetime | yes |  |  |
| `order_delivered_carrier_date` | datetime | yes |  |  |
| `order_delivered_customer_date` | datetime | yes |  |  |
| `order_estimated_delivery_date` | date | no |  |  |
| `_record_number` | int unsigned | no |  |  |

### `order_items`

Grain: one item within an order (`order_item_id` = 1, 2, ...). An order has 0..n items; an item with quantity 2 appears as two rows.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `order_id` | char(32) | no | PRI |  |
| `order_item_id` | smallint unsigned | no | PRI | item sequence within the order |
| `product_id` | char(32) | no | MUL |  |
| `seller_id` | char(32) | no | MUL |  |
| `shipping_limit_date` | datetime | no |  |  |
| `price` | decimal(10,2) | no |  |  |
| `freight_value` | decimal(10,2) | no |  |  |
| `_record_number` | int unsigned | no |  |  |

### `order_payments`

Grain: one payment record of an order. An order can be paid with several records (vouchers, split payments).

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `order_id` | char(32) | no | PRI |  |
| `payment_sequential` | smallint unsigned | no | PRI |  |
| `payment_type` | varchar(16) | no | MUL |  |
| `payment_installments` | smallint unsigned | no |  |  |
| `payment_value` | decimal(10,2) | no |  |  |
| `_record_number` | int unsigned | no |  |  |

### `order_reviews`

Grain: one (review, order) pair. `review_id` alone is **not** unique in the source, and an order can have several reviews, so the key is `(review_id, order_id)`. `review_creation_date` is a DATE.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `review_id` | char(32) | no | PRI |  |
| `order_id` | char(32) | no | PRI |  |
| `review_score` | tinyint unsigned | no |  |  |
| `review_comment_title` | varchar(255) | yes |  |  |
| `review_comment_message` | text | yes |  |  |
| `review_creation_date` | date | no |  |  |
| `review_answer_timestamp` | datetime | no |  |  |
| `_record_number` | int unsigned | no |  |  |

### `record_issues`

Current run only. One row per record that was *kept* but flagged by a rule (see docs/CLEANING_RULES.md), with the observed raw value and the action taken. Each row traces to exactly one raw record: `source_table` + `raw_load_id` + `source_record_number` (`_record_number` in raw); `source_file` names the file. `record_origin = 'pipeline'` marks rows the pipeline added (supplemental category translations), traced to the first products record that required them.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `issue_id` | bigint unsigned | no | PRI |  |
| `run_id` | bigint unsigned | no |  |  |
| `table_name` | varchar(64) | no | MUL |  |
| `record_key` | varchar(100) | no |  |  |
| `column_name` | varchar(64) | yes |  |  |
| `rule_id` | varchar(48) | no |  |  |
| `severity` | enum('error','warning','info') | no |  |  |
| `observed_value` | varchar(255) | yes |  |  |
| `action` | varchar(255) | no |  |  |
| `record_origin` | enum('source','pipeline') | no |  |  |
| `source_table` | varchar(64) | no | MUL |  |
| `raw_load_id` | bigint unsigned | no |  |  |
| `source_file` | varchar(255) | no |  |  |
| `source_record_number` | int unsigned | no |  |  |
| `description` | varchar(500) | no |  |  |

### `quarantine`

Current run only. Records that could not be staged, with the rule, reason, raw load id, source record number and the complete raw record as JSON. Nothing is silently deleted.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `quarantine_id` | bigint unsigned | no | PRI |  |
| `run_id` | bigint unsigned | no |  |  |
| `table_name` | varchar(64) | no | MUL |  |
| `raw_load_id` | bigint unsigned | no |  |  |
| `record_number` | int unsigned | no |  |  |
| `rule_id` | varchar(48) | no |  |  |
| `reason` | varchar(500) | no |  |  |
| `record_json` | json | no |  |  |

### `duplicate_groups`

Current run only. One row per group of raw records identical in every source column. The survivor (first record) is staged; the removed copies are listed by `_record_number` in `removed_record_numbers`. No values are copied; `row_hash` = SHA2(CAST(JSON_ARRAY(source columns) AS CHAR CHARACTER SET utf8mb4), 256) recomputes the group from raw (group by the hash; see docs/CLEANING_RULES.md).

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `group_id` | bigint unsigned | no | PRI |  |
| `run_id` | bigint unsigned | no |  |  |
| `table_name` | varchar(64) | no | MUL |  |
| `raw_load_id` | bigint unsigned | no |  |  |
| `source_file` | varchar(255) | no |  |  |
| `row_hash` | char(64) | no |  |  |
| `copies_in_source` | int unsigned | no |  |  |
| `copies_removed` | int unsigned | no |  |  |
| `survivor_record_number` | int unsigned | no |  |  |
| `removed_record_numbers` | json | no |  |  |

### `staging_run_log`

Persistent (kept across runs). One row per staging run, with the raw `load_id` used for each table.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `run_id` | bigint unsigned | no | PRI |  |
| `is_synthetic` | tinyint(1) | no |  |  |
| `raw_load_ids` | json | no |  | table -> raw load_id used |
| `status` | enum('running','succeeded','failed') | no |  |  |
| `message` | varchar(1000) | yes |  |  |
| `started_at_utc` | datetime(6) | no |  |  |
| `finished_at_utc` | datetime(6) | yes |  |  |

### `staging_table_stats`

Persistent. Row reconciliation per run and table: `raw_rows = staged_rows + exact_duplicates_removed + quarantined_rows`.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `run_id` | bigint unsigned | no | PRI |  |
| `table_name` | varchar(64) | no | PRI |  |
| `raw_load_id` | bigint unsigned | no |  |  |
| `raw_rows` | int unsigned | no |  |  |
| `exact_duplicates_removed` | int unsigned | no |  |  |
| `quarantined_rows` | int unsigned | no |  |  |
| `staged_rows` | int unsigned | no |  |  |

### `cleaning_audit`

Persistent. How many rows or values each cleaning rule affected, per run and table.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `run_id` | bigint unsigned | no | PRI |  |
| `table_name` | varchar(64) | no | PRI |  |
| `rule_id` | varchar(48) | no | PRI |  |
| `rows_affected` | int unsigned | no |  |  |

### `dq_run_log`

Persistent. One row per data-quality run with its summary counts.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `dq_run_id` | bigint unsigned | no | PRI |  |
| `staging_run_id` | bigint unsigned | yes |  |  |
| `total_checks` | int unsigned | no |  |  |
| `passed` | int unsigned | no |  |  |
| `failed` | int unsigned | no |  |  |
| `warnings` | int unsigned | no |  |  |
| `started_at_utc` | datetime(6) | no |  |  |
| `finished_at_utc` | datetime(6) | no |  |  |

### `dq_check_results`

Persistent. One row per check per data-quality run.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `dq_run_id` | bigint unsigned | no | PRI |  |
| `check_id` | varchar(120) | no | PRI |  |
| `layer` | varchar(16) | no |  |  |
| `table_name` | varchar(64) | no |  |  |
| `check_type` | varchar(32) | no |  |  |
| `severity` | enum('error','warning') | no |  |  |
| `status` | enum('passed','failed','warning') | no |  |  |
| `violations` | bigint unsigned | no |  |  |
| `description` | varchar(500) | no |  |  |

## Warehouse layer (`olist_warehouse`)

[KPIS.md](KPIS.md) describes the KPI views on top of these tables.

### `dim_date`

Calendar dimension. Grain: day. Covers every date referenced by any fact. `date_key` = yyyymmdd.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `date_key` | int | no | PRI | yyyymmdd |
| `full_date` | date | no | UNI |  |
| `year` | smallint | no |  |  |
| `quarter` | tinyint | no |  |  |
| `month` | tinyint | no |  |  |
| `month_name` | varchar(9) | no |  |  |
| `calendar_month` | char(7) | no |  | yyyy-mm |
| `day_of_month` | tinyint | no |  |  |
| `day_of_week` | tinyint | no |  | 1 = Monday ... 7 = Sunday |
| `day_name` | varchar(9) | no |  |  |
| `iso_week` | tinyint | no |  |  |
| `is_weekend` | tinyint(1) | no |  |  |

### `dim_customer`

Grain: `customer_id` (per-order customer). Surrogate key `customer_key`. Coordinates come from `zip_code_locations` (NULL if the zip prefix has no known location).

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `customer_key` | int unsigned | no | PRI |  |
| `customer_id` | char(32) | no | UNI |  |
| `customer_unique_id` | char(32) | no | MUL | identifies the person across orders |
| `zip_code_prefix` | char(5) | yes |  |  |
| `city` | varchar(64) | yes |  |  |
| `state` | char(2) | yes | MUL |  |
| `latitude` | double | yes |  | zip-prefix median; NULL if unknown |
| `longitude` | double | yes |  |  |

### `dim_seller`

Grain: seller. Surrogate key `seller_key`.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `seller_key` | int unsigned | no | PRI |  |
| `seller_id` | char(32) | no | UNI |  |
| `zip_code_prefix` | char(5) | yes |  |  |
| `city` | varchar(64) | yes |  |  |
| `state` | char(2) | yes | MUL |  |
| `latitude` | double | yes |  |  |
| `longitude` | double | yes |  |  |

### `dim_product`

Grain: product. Missing category is stored as `'unknown'`. `volume_cm3` = length × height × width (NULL if any dimension is missing).

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `product_key` | int unsigned | no | PRI |  |
| `product_id` | char(32) | no | UNI |  |
| `category_name` | varchar(64) | no |  | Portuguese; 'unknown' if missing |
| `category_name_english` | varchar(64) | no | MUL | 'unknown' if missing |
| `name_length` | smallint unsigned | yes |  |  |
| `description_length` | smallint unsigned | yes |  |  |
| `photos_qty` | smallint unsigned | yes |  |  |
| `weight_g` | int unsigned | yes |  |  |
| `length_cm` | smallint unsigned | yes |  |  |
| `height_cm` | smallint unsigned | yes |  |  |
| `width_cm` | smallint unsigned | yes |  |  |
| `volume_cm3` | int unsigned | yes |  |  |

### `fact_orders`

Grain: order. Item, payment and review measures are pre-aggregated per order before joining, so totals never fan out. Delivery measures are NULL for undelivered orders.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `order_key` | int unsigned | no | PRI |  |
| `order_id` | char(32) | no | UNI |  |
| `customer_key` | int unsigned | no | MUL |  |
| `order_status` | varchar(16) | no | MUL |  |
| `purchase_date_key` | int | no | MUL |  |
| `approved_date_key` | int | yes | MUL |  |
| `delivered_carrier_date_key` | int | yes | MUL |  |
| `delivered_customer_date_key` | int | yes | MUL |  |
| `estimated_delivery_date_key` | int | no | MUL |  |
| `purchase_ts` | datetime | no |  |  |
| `approved_ts` | datetime | yes |  |  |
| `delivered_carrier_ts` | datetime | yes |  |  |
| `delivered_customer_ts` | datetime | yes |  |  |
| `estimated_delivery_date` | date | no |  |  |
| `item_count` | smallint unsigned | no |  |  |
| `seller_count` | smallint unsigned | no |  |  |
| `items_price_total` | decimal(12,2) | no |  |  |
| `freight_total` | decimal(12,2) | no |  |  |
| `payment_count` | smallint unsigned | no |  |  |
| `payment_total` | decimal(12,2) | no |  |  |
| `review_count` | smallint unsigned | no |  |  |
| `review_score_avg` | decimal(3,2) | yes |  |  |
| `is_delivered` | tinyint(1) | no |  | status delivered AND delivery date present |
| `delivery_days` | decimal(7,2) | yes |  | purchase -> customer delivery |
| `delivery_vs_estimate_days` | int | yes |  | delivery date - estimated date; > 0 means late |
| `is_late` | tinyint(1) | yes |  | NULL when not delivered |

### `fact_order_items`

Grain: order item. Additive measures: `price`, `freight_value`.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `order_key` | int unsigned | no | PRI |  |
| `order_item_id` | smallint unsigned | no | PRI |  |
| `order_id` | char(32) | no |  |  |
| `product_key` | int unsigned | no | MUL |  |
| `seller_key` | int unsigned | no | MUL |  |
| `customer_key` | int unsigned | no | MUL |  |
| `purchase_date_key` | int | no | MUL |  |
| `shipping_limit_ts` | datetime | no |  |  |
| `price` | decimal(10,2) | no |  |  |
| `freight_value` | decimal(10,2) | no |  |  |

### `fact_payments`

Grain: payment record. Additive measure: `payment_value`.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `order_key` | int unsigned | no | PRI |  |
| `payment_sequential` | smallint unsigned | no | PRI |  |
| `order_id` | char(32) | no |  |  |
| `customer_key` | int unsigned | no | MUL |  |
| `purchase_date_key` | int | no | MUL |  |
| `payment_type` | varchar(16) | no | MUL |  |
| `payment_installments` | smallint unsigned | no |  |  |
| `payment_value` | decimal(10,2) | no |  |  |

### `fact_reviews`

Grain: (review, order) pair. `response_hours` = answer timestamp − creation date.

| Column | Type | Null | Key | Notes |
|---|---|---|---|---|
| `review_id` | char(32) | no | PRI |  |
| `order_key` | int unsigned | no | PRI |  |
| `order_id` | char(32) | no |  |  |
| `customer_key` | int unsigned | no | MUL |  |
| `review_score` | tinyint unsigned | no |  |  |
| `has_title` | tinyint(1) | no |  |  |
| `has_comment` | tinyint(1) | no |  |  |
| `creation_date_key` | int | no | MUL |  |
| `answer_ts` | datetime | no |  |  |
| `response_hours` | decimal(8,2) | yes |  | creation date -> answer |
