# Data-quality framework

Implemented in `src/olist_analytics/quality.py`, run with
`olist-pipeline quality` (or as the last step of `olist-pipeline run`).

## How a check works

A check is one SQL query that returns the **number of violating records**,
plus an optional query that returns up to five example keys. Each check has:

| Field | Meaning |
|---|---|
| `check_id` | Stable, unique ID, e.g. `staging.order_items.order_id.fk.orders` |
| `layer` / `table` | Where it runs: `raw`, `staging` or `warehouse` |
| `check_type` | Rule family (see below) |
| `severity` | `error`: any violation fails the check. `warning`: reported, but expected or tolerable. |
| `status` | `passed` (0 violations), `failed` (error with violations) or `warning` (warning with violations) |

The SQL uses `{{raw}}`, `{{staging}}` and `{{warehouse}}` placeholders, so the
same checks run against the real schemas and the `olist_test_*` schemas. All
identifiers are validated and quoted; checks never use user input.

The pipeline exits with code **3** if any check fails.

## Rule families

| Family (`check_type`) | What it verifies | Factory |
|---|---|---|
| `not_null` | Required column has no NULLs | `not_null` |
| `unique` | Key (single or composite) has no duplicates | `unique` |
| `foreign_key` | Every child key exists in the parent (referential integrity) | `foreign_key` |
| `accepted_values` | Low-cardinality column only holds documented values | `accepted_values` |
| `value_range` | Numeric value within bounds | `value_range` |
| `date_range` | Date within the plausible period | `date_range` |
| `date_order` | Lifecycle timestamps in chronological order | `date_order` |
| `duplicate` | Exact duplicate rows (all source columns) | `duplicate_rows` |
| `row_count` | Raw rows equal `rows_loaded` in the load log | `equal_values` |
| `malformed` | Source records rejected during the latest load | `custom` |
| `reconciliation` | Row counts agree between layers and audit tables | `equal_values` |
| `sum_reconciliation` | Amounts agree between layers (no fan-out) | `equal_values` |
| `traceability` | Every flagged record traces to exactly one raw record of the staged load | `custom` |
| `duplicate_audit` | Duplicate groups add up to the removed rows; survivors kept, copies removed | `custom` |
| `completeness`, `consistency`, `quarantine` | Specific business-rule checks | `custom` |

## Catalogue (156 checks)

| Layer | Checks | Error | Warning | Contents |
|---|---:|---:|---:|---|
| raw | 27 | 9 | 18 | Per table: row count vs load log (error), rejected records (warning), exact duplicates (warning). Runs on the latest successful load. |
| staging | 112 | 94 | 18 | Not-null (31), unique keys (10), referential integrity (9), accepted values (4), value ranges (6), date ranges (4), date order (5), raw→staging reconciliation (2 per table), issue traceability (1 per table + 2), duplicate audit (1 per table + 1), audit consistency, quarantine count, completeness. |
| warehouse | 17 | 16 | 1 | Row counts vs staging (7), unique natural keys (4), price total vs staging and four no-fan-out sum checks (5), missing coordinates. |

Raw-to-staging reconciliation runs per table:

- `staging.<table>.reconcile_raw`: `raw_rows = staged + exact duplicates removed + quarantined`.
- `staging.<table>.reconcile_table`: `staged_rows` in the stats equals the rows actually in the staging table.

Audit-trail checks (all `error`):

- `staging.<table>.issues_traceable`: every `record_issues` row tracing to the
  table joins a raw record on `(raw_load_id, source_record_number)`.
- `staging.record_issues.load_matches_run`: `raw_load_id` is the load that run
  staged and `source_file` is that load's file name.
- `staging.record_issues.pipeline_rows_documented`: every pipeline-origin issue
  has its supplemental `category_translation` row.
- `staging.<table>.duplicate_groups_consistent`: every duplicate group's
  survivor is staged (or quarantined by a later rule) and no removed copy is staged.
- `staging.duplicate_groups.match_removed_counts`: per table, the groups'
  `copies_removed` add up to `exact_duplicates_removed` and point to the staged load.

### Warning-level checks

These are reported but do not fail the run, because the condition is a known
property of the source data rather than a pipeline error:

| Check | Why it is a warning |
|---|---|
| `raw.*.exact_duplicates` | The source can contain duplicate rows (geolocation does); staging removes them. |
| `raw.*.rejected_records` | Rejected records are stored and capped by the reject ratio (1% by default). |
| `staging.{customers,sellers}.*.fk.zip_code_locations` | Not every zip prefix has geolocation points. |
| `staging.order_payments.payment_installments.range` | 0 instalments occur in the source. |
| `staging.products.product_weight_g.range` | Weight 0 occurs in the source. |
| `staging.*.date_range` | Bounds: purchases 2016–2018; estimated delivery, shipping limit and review answer 2016–2019. |
| `staging.orders.*<=*` (date order) | Lifecycle timestamps are sometimes out of order in the source. |
| `staging.orders.customer_id.unique` | One order per `customer_id` is observed but not assumed. |
| `staging.orders.without_items`, `without_payments` | Canceled or unavailable orders may have no items or payments. |
| `staging.orders.payment_vs_items_total` | Payments can differ from items + freight (vouchers, interest). |
| `staging.quarantine.records` | Quarantined records are expected to be reviewed, not hidden. |
| `warehouse.dim_customer.missing_coordinates` | Follows from zip prefixes without geolocation. |

## Report

`write_report` writes `data_quality_report[_synthetic].md` and `.json` to
`OLIST_REPORTS_DIR` (default `reports/`, git-ignored). The report contains:

1. dataset label (SYNTHETIC or original) and summary: total, passed, failed, warnings;
2. affected tables: checks, failures, warnings and violating records per table;
3. every failed or warning check with its violation count and example keys;
4. cleaning audit, flagged-record counts and quarantine counts for the latest staging run;
5. the full list of checks and their status.

Reports contain no timestamps or run IDs, so identical input gives a
byte-identical report. Results are also stored in
`olist_staging.dq_run_log` and `olist_staging.dq_check_results`.

## Results

### Synthetic sample (committed)

[`docs/reports/data_quality_report_synthetic.md`](reports/data_quality_report_synthetic.md)
is generated from the **synthetic** sample (`olist-pipeline run --sample
--schema-prefix olist_test --reports docs/reports`): **156 checks, 150 passed, 0 failed,
6 warnings**. The warnings come from quirks the generator deliberately plants
(duplicate geolocation rows, zip prefixes without coordinates, an order with a
payment mismatch, orders without items). These numbers describe randomly
generated test data and **say nothing about the real Olist business**.

### Original dataset (local only)

Validated in a disposable development database with the original files
(never committed): **156 checks, 143 passed, 0 failed, 13 warnings**. All 13
are known source-data properties listed above (for example 261,831 exact
duplicate geolocation rows, 279 customer zip prefixes without coordinates and
775 orders without items). The real-data report is written to the git-ignored
`reports/` folder and must not be committed.
