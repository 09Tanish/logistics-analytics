# Cleaning rules (raw → staging)

Cleaning is implemented in `src/olist_analytics/cleaning.py` as pure pandas
functions (no database access, fully unit tested in `tests/test_cleaning.py`)
and orchestrated by `src/olist_analytics/staging.py`.

## Principles

1. **The raw layer is never modified.** Staging reads the latest successful
   raw load of each table and writes new, typed tables. Every staged row keeps
   `_record_number`, so it can be traced back to its raw row and source line.
2. **Nothing is silently deleted.** Every record that is not staged is either
   an *exact duplicate* (counted, and listed by group in
   `staging.duplicate_groups`; all copies remain in raw) or *quarantined*
   (stored in `staging.quarantine` with its complete raw values as JSON, the
   rule and the reason).
3. **Questionable values are flagged, not hidden.** A record that is kept but
   looks wrong gets a row in `staging.record_issues` with the observed raw
   value, the action taken and the raw record it comes from (see
   [Traceability](#traceability-of-flagged-records)).
4. **Every rule is counted.** `staging.cleaning_audit` stores, per run, table
   and rule, how many rows or values the rule affected.
5. **Every run reconciles.** For every table,
   `raw_rows = staged_rows + exact_duplicates_removed + quarantined_rows`
   (`staging.staging_table_stats`, verified by DQ checks).

## Processing order (per table)

1. Remove exact duplicate rows (identical in every source column; the first is kept).
2. Standardise text: normalise line breaks in free text, trim whitespace,
   convert blank values to NULL.
3. Convert types column by column (identifiers, zip prefixes, states, text,
   integers, decimals, floats, timestamps). A bad **required** value
   quarantines the record. A bad **optional** value becomes NULL and is flagged.
4. Truncate date-only columns to dates.
5. Check accepted values (order status, payment type). Unexpected values are kept and flagged.
6. Quarantine records whose primary key repeats with different values.
7. Apply table-specific consistency rules (flags only).

Then across tables:

8. Translate product categories, supplementing missing translations.
9. Quarantine orphans: child records whose enforced foreign key has no parent
   (in dependency order, so the orphans of a quarantined parent are caught too).
10. Derive one location per zip prefix (`zip_code_locations`).

## Rule catalogue

The rule IDs are those in `cleaning.RULES`. Outcomes:

- **changed**: the value is standardised and the change is counted in the audit.
- **flagged**: the record is kept and logged in `record_issues`.
- **quarantined**: the record is moved to `quarantine`.

| Rule ID | Outcome | Severity | Applies to | Description |
|---|---|---|---|---|
| `EXACT_DUPLICATE_REMOVED` | removed (counted) | – | all tables | Row identical to an earlier row in every source column; first occurrence kept, all copies remain in raw. |
| `WHITESPACE_TRIMMED` | changed | – | all text values | Leading/trailing whitespace removed. |
| `LINE_BREAKS_NORMALISED` | changed | – | review title/message | CRLF and CR inside text converted to LF. |
| `BLANK_TO_NULL` | changed | – | all columns | Empty source value → NULL. |
| `ID_LOWERCASED` | changed | – | 32-char hash ids | Converted to lower case. |
| `TEXT_STANDARDISED` | changed | – | city names, status, payment type, category | Lower-cased. City names are also stripped of accents and repeated spaces (`São  Paulo` → `sao paulo`). |
| `STATE_UPPERCASED` | changed | – | state codes | Converted to upper case. |
| `ZIP_ZERO_PADDED` | flagged | warning | zip prefixes | Prefix with 1–4 digits left-padded with zeros to 5 (`1037` → `01037`). |
| `INVALID_VALUE_SET_NULL` | flagged | warning | optional columns | Value cannot be parsed for its type (or is not a valid state or zip); set to NULL. |
| `MISSING_REQUIRED_VALUE` | quarantined | error | required columns | Required value is blank. |
| `INVALID_REQUIRED_VALUE` | quarantined | error | required columns | Required value cannot be parsed or is out of range (`review_score` 1–5, `order_item_id` and `payment_sequential` 1–1000). |
| `DUPLICATE_KEY` | quarantined | error | tables with a primary key | Key already used by an earlier record with different values; the later record is quarantined. |
| `ORPHAN_RECORD` | quarantined | error | enforced foreign keys | Foreign key value has no parent record. |
| `UNEXPECTED_VALUE` | flagged | warning | order status, payment type | Value outside the documented accepted values (kept as is). |
| `DATE_HAS_TIME_COMPONENT` | flagged | warning | estimated delivery date, review creation date | Date-only column had a non-midnight time; the time is dropped. |
| `ORDER_TIMESTAMP_SEQUENCE` | flagged | warning | orders | Lifecycle timestamps out of order (approved, carrier or delivery before purchase; carrier before approval; delivery before carrier). |
| `ORDER_STATUS_DATE_MISMATCH` | flagged | warning | orders | Status `delivered` without a delivery date, or a delivery date on a `canceled`/`unavailable` order. |
| `COORDINATES_OUTSIDE_BRAZIL` | flagged | warning | geolocation | Point outside Brazil's bounding box (lat −33.76…5.28, lng −73.99…−28.80). Kept, `is_within_brazil = 0`, excluded from per-zip coordinates. |
| `PAYMENT_ZERO_INSTALLMENTS` | flagged | warning | payments | 0 instalments. |
| `PAYMENT_ZERO_VALUE` | flagged | info | payments | Payment value 0.00. |
| `PAYMENT_TYPE_NOT_DEFINED` | flagged | warning | payments | Payment type `not_defined`. |
| `REVIEW_ANSWERED_BEFORE_CREATION` | flagged | warning | reviews | Answer timestamp earlier than the creation date. |
| `PRODUCT_CATEGORY_MISSING` | flagged | info | products | No category (kept with NULL; `'unknown'` in the warehouse). |
| `PRODUCT_DIMENSIONS_MISSING` | flagged | info | products | Weight or any dimension missing (kept with NULL). |
| `CATEGORY_TRANSLATION_SUPPLEMENTED` | flagged | info | category translation | Category used by products but missing from the translation file; a documented English name is added (`is_supplemental = 1`). |
| `CATEGORY_UNTRANSLATED` | flagged | warning | category translation | No translation known at all; the Portuguese name is used as the English name. |

## Required columns

A record is quarantined if one of these is blank or invalid:

| Table | Required columns |
|---|---|
| category_translation | product_category_name, product_category_name_english |
| geolocation | zip prefix, lat, lng |
| customers | customer_id, customer_unique_id |
| sellers | seller_id |
| products | product_id |
| orders | order_id, customer_id, order_status, order_purchase_timestamp, order_estimated_delivery_date |
| order_items | all columns |
| order_payments | all columns |
| order_reviews | review_id, order_id, review_score, review_creation_date, review_answer_timestamp |

## Type handling

| Source type | Staging type | Parse rule |
|---|---|---|
| hash id | `CHAR(32)` ascii_bin | exactly 32 hex characters (after lower-casing) |
| zip prefix | `CHAR(5)` | 1–5 digits, left-padded to 5; **never converted to a number** |
| state | `CHAR(2)` | one of the 26 states + DF |
| integer | `SMALLINT`/`INT` | digits only |
| money | `DECIMAL(10,2)` | non-negative, at most 2 decimals (parsed with `Decimal`, no float rounding) |
| coordinate | `DOUBLE` | signed decimal, optional exponent |
| timestamp | `DATETIME` | exactly `YYYY-MM-DD HH:MM:SS` |
| date-only | `DATE` | timestamp format; the time part is dropped (and flagged if not midnight) |
| free text | `VARCHAR`/`TEXT` | kept verbatim apart from trimming and line-break normalisation |

## Supplemental category translations

The official translation file lacks two categories that occur in
`products`. The pipeline adds them and flags them (`is_supplemental = 1`):

| Portuguese | English (supplemental) |
|---|---|
| `pc_gamer` | `pc_gamer` |
| `portateis_cozinha_e_preparadores_de_alimentos` | `portable_kitchen_and_food_preparers` |

Any other missing category would get its Portuguese name and the
`CATEGORY_UNTRANSLATED` warning.

## Traceability of flagged records

Each `record_issues` row keeps the original fields (`table_name`,
`record_key`, `column_name`, `rule_id`, `severity`, `observed_value`,
`action`) and adds:

| Column | Meaning |
|---|---|
| `record_origin` | `source`: the flagged record was read from the source file. `pipeline`: the flagged row was added by the pipeline. |
| `source_table` | Raw table holding the record the issue traces to |
| `raw_load_id` | The raw load staged by this run (`etl_load_log.load_id`) |
| `source_file` | That load's source file name |
| `source_record_number` | `_record_number` of the raw record (its position in the file) |
| `description` | The rule's description from `cleaning.RULES` |

So every issue leads to exactly one raw record:

```sql
SELECT i.rule_id, i.action, r.*
FROM olist_staging.record_issues AS i
JOIN olist_raw.orders AS r                   -- the table named in i.source_table
  ON r._load_id = i.raw_load_id AND r._record_number = i.source_record_number
WHERE i.source_table = 'orders';
```

**Rows added by the pipeline.** A supplemental category translation
(`CATEGORY_TRANSLATION_SUPPLEMENTED`, `CATEGORY_UNTRANSLATED`) is not in the
translation file. It is added to `staging.category_translation` with
`is_supplemental = 1` and `_record_number` NULL, because products use a
category the file does not translate. Its issue has `record_origin =
'pipeline'`, `table_name = 'category_translation'`, `source_table =
'products'` and, as `source_record_number`, the **first** products record
using that category (`record_key`). All products records that required the
row are:

```sql
SELECT p._record_number, p.product_id
FROM olist_staging.record_issues AS i
JOIN olist_raw.products AS p ON p._load_id = i.raw_load_id
WHERE i.record_origin = 'pipeline'
  AND LOWER(TRIM(p.product_category_name)) = i.record_key;
```

## Exact duplicate audit

Removing exact duplicates keeps the first record of each group and drops the
later copies from staging (all copies stay in raw). `staging.duplicate_groups`
records one row per group for the latest run:

| Column | Meaning |
|---|---|
| `table_name`, `raw_load_id`, `source_file` | Where the group was found |
| `row_hash` | SHA-256 of the shared source values (see below) |
| `copies_in_source` | Records in the group (survivor + removed) |
| `copies_removed` | Copies not staged |
| `survivor_record_number` | `_record_number` of the kept (first) record |
| `removed_record_numbers` | JSON array of the removed copies' `_record_number`s, ascending |

Only positions and a hash are stored, never a copy of the values. Per table,
`SUM(copies_removed)` equals `exact_duplicates_removed` in
`staging_table_stats` (a DQ check). The audit is reproducible from raw:

```sql
-- Recompute the groups of one table from the raw layer
SELECT SHA2(CAST(JSON_ARRAY(geolocation_zip_code_prefix, geolocation_lat,
                            geolocation_lng, geolocation_city, geolocation_state)
            AS CHAR CHARACTER SET utf8mb4), 256)        AS row_hash,
       MIN(_record_number)                              AS survivor_record_number,
       COUNT(*) - 1                                     AS copies_removed
FROM olist_raw.geolocation
WHERE _load_id = <raw_load_id>
GROUP BY row_hash
HAVING COUNT(*) > 1;
```

The hash uses the source columns in file order, and Python
(`cleaning.duplicate_row_hash`) computes the same value. Two details matter:

- `CHARACTER SET utf8mb4` makes the hash independent of the client's
  connection character set (otherwise accented values such as `são paulo`
  hash differently in a latin1 session).
- Group by the hash, not by the columns. Raw columns use `utf8mb4_bin`, a
  PAD SPACE collation that treats `'abc'` and `'abc '` as equal; the hash,
  like the pipeline, keeps them apart.

On the original data this recomputation reproduces all 128,174 geolocation
groups (261,831 removed copies) exactly.

## Where to look

```sql
-- What did the latest run change?
SELECT * FROM olist_staging.cleaning_audit
WHERE run_id = (SELECT MAX(run_id) FROM olist_staging.staging_run_log WHERE status = 'succeeded');

-- Which records were flagged, and why?
SELECT table_name, rule_id, severity, COUNT(*) FROM olist_staging.record_issues
GROUP BY table_name, rule_id, severity;

-- Which records were not staged? (raw values as JSON)
SELECT table_name, rule_id, reason, record_json FROM olist_staging.quarantine;

-- Which exact duplicates were removed?
SELECT table_name, COUNT(*) AS groups_, SUM(copies_removed) AS removed
FROM olist_staging.duplicate_groups GROUP BY table_name;
```

The data-quality report (`olist-pipeline quality`) also summarises the
cleaning audit, issues and quarantine for the latest run.
