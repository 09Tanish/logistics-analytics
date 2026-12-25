# Data engineering (Phase 1)

How the nine Olist CSV files become a validated, audited star schema in
MySQL 8. Related documents:

- [CLEANING_RULES.md](CLEANING_RULES.md): every cleaning rule
- [DATA_QUALITY.md](DATA_QUALITY.md): the data-quality framework
- [DATA_DICTIONARY.md](DATA_DICTIONARY.md): every table and column
- [DIMENSIONAL_MODEL.md](DIMENSIONAL_MODEL.md): facts, dimensions, grain and cardinality
- [KPIS.md](KPIS.md): the KPI views and what their columns mean
- [CLOUD_DATABASE.md](CLOUD_DATABASE.md): how to set up a cloud copy of the synthetic sample
- [DATASET.md](DATASET.md): the source files, licence and handling rules

## Architecture

```
 nine CSV files (original: local only │ synthetic: data/sample/)
        │
        │  olist-pipeline profile ─────► reports/profiling_report.md / .json
        ▼
 ┌─────────────────────────────┐  contract check, per-record validation,
 │ ingestion.py + csv_reader.py│  SHA-256 idempotency, reject log
 └──────────────┬──────────────┘
                ▼
 olist_raw        1 table per file, every value as text, exactly as read
                  + etl_load_log, etl_load_rejects
                │  cleaning.py (pure pandas) + staging.py
                ▼
 olist_staging    typed, standardised, keyed tables
                  + record_issues, quarantine, duplicate_groups (current run)
                  + staging_run_log, staging_table_stats, cleaning_audit,
                    dq_run_log, dq_check_results (persistent)
                │  sql/warehouse/*.sql
                ▼
 olist_warehouse  star schema: dim_date, dim_customer, dim_seller, dim_product,
                  fact_orders, fact_order_items, fact_payments, fact_reviews
                  + 10 KPI views (kpi_*), 3 detail views (detail_*)
                │
                └─ quality.py: 156 checks on all three layers
                               ─► reports/data_quality_report.md / .json
```

### Schemas

| Schema | Purpose | Written by | Rebuilt? |
|---|---|---|---|
| `olist_raw` | Faithful, replayable copy of each file plus the load audit | `ingest` | Never: loads are appended as new batches (`_load_id`) |
| `olist_staging` | Cleaned and typed data, issues, quarantine, run/DQ audit | `stage`, `quality` | Data tables on every `stage` run; audit tables are kept |
| `olist_warehouse` | Star schema and KPI views for analysis and dashboards | `warehouse` | On every `warehouse` run |
| `olist_test_raw`, `olist_test_staging`, `olist_test_warehouse` | The same three layers for the **synthetic** sample and the integration tests | `--schema-prefix olist_test`, pytest | As above |

Schema names come from `.env` (`OLIST_DB_RAW_SCHEMA`,
`OLIST_DB_STAGING_SCHEMA`, `OLIST_DB_WAREHOUSE_SCHEMA`). `--schema-prefix X`
switches all three to `X_raw`, `X_staging`, `X_warehouse`. SQL scripts use
`{{raw}}`, `{{staging}}` and `{{warehouse}}` placeholders, which are replaced
with validated, back-quoted names.

### Keeping synthetic and real data apart

- Synthetic data is identified by **content**, not only by its manifest
  (`dataset_identity.py`). The generator is deterministic, so each of the
  nine synthetic files has a fixed SHA-256 fingerprint (and so does the
  manifest). A folder is:
  - **synthetic** if all nine files match the fingerprints. With a manifest,
    the manifest's SHA-256 must match too. Without a manifest (a copy
    that lost it), the folder is still synthetic;
  - **real** if no file matches a fingerprint and there is no manifest;
  - **refused** in every other case: incomplete, modified, swapped or
    mixed synthetic files, a manifest copied next to real files, or a
    tampered or broken manifest.
- The CLI refuses to load synthetic data without `--schema-prefix`, and
  `ingest_directory` refuses it unless called with `allow_synthetic=True`.
  Both checks run before any database access, so synthetic data cannot
  reach the real schemas even when its manifest is missing.
- Only the synthetic sample may leave the computer. `ingest_directory` refuses
  every other folder if the database server is
  [remote](#database-connections), before it connects.
- `etl_load_log.is_synthetic` records the kind of every load. Ingestion
  refuses to load real data into a schema that holds synthetic data, and
  vice versa.
- Reports from synthetic data are named `*_synthetic` and carry a SYNTHETIC
  banner. Synthetic results are for testing only and are never business insights.

## Commands

```text
olist-pipeline <command> [--source DIR | --sample] [--schema-prefix P]
                         [--reports DIR] [--max-reject-ratio R]
```

| Command | Does |
|---|---|
| `profile` | Profile the nine files (no database) |
| `init-db` | Check that the raw layer is ready (no DDL when it is) and create the persistent staging audit tables (idempotent) |
| `ingest` | Load the files into the raw layer |
| `stage` | Rebuild staging from the latest successful raw loads |
| `warehouse` | Rebuild the star schema and the KPI views from staging |
| `quality` | Run all checks, store the results, write the report |
| `run` | `init-db` → `ingest` → `stage` → `warehouse` → `quality` |

Exit codes: `0` success, `1` error, `2` configuration/usage error, `3` data
quality failed (an error-level check found violations).

`olist-profile [DIR] [--output DIR]` is a stand-alone profiling command, and
`olist-dashboard [--output DIR]` builds the [web page](DASHBOARD.md) with the KPIs
of the synthetic sample.

## Step A: profiling

`profiling.py` reads every file with the same validating reader as ingestion
and reports, per file:

- size, SHA-256, BOM, line endings, multi-line records and rejected records;
- rows, columns, exact duplicate rows;
- primary-key duplicates and blanks, and single-column key candidates;
- per column: contract and inferred types, missing values (count and %),
  distinct values, length range, surrounding whitespace, values invalid for
  the contract type, upper-case and non-ASCII counts (text), line breaks
  (free text), numeric distribution (min, quartiles, max, mean, std, zeros,
  negatives), date ranges, top values (low-cardinality columns) and values
  outside the accepted set;
- for every relationship: orphan rows and keys, the maximum number of
  children per parent, and the observed cardinality.

The output is deterministic (sorted, no timestamps). The synthetic profile is
committed as [`docs/reports/profiling_report_synthetic.md`](reports/profiling_report_synthetic.md),
and a test checks that it is reproduced byte for byte.

## Step B and C: raw layer and ingestion

Raw tables (`ddl.py`) have the CSV's columns in the CSV's order, with the
original names. Every value is `VARCHAR(255) NOT NULL` (`MEDIUMTEXT` for
review comments), stored exactly as read, so nothing is lost or reinterpreted
(leading zeros, odd formats and typos all survive). Two lineage columns are
added: `_load_id` (FK to `etl_load_log`) and `_record_number`. Collation is
`utf8mb4_bin`, so comparisons are exact. Raw tables are created, and older raw
tables with another collation converted, by the administrator with
`olist-admin migrate` (see [Database permissions](#database-permissions)).

Ingestion workflow for one run:

1. **Pre-flight.** All nine files must exist and their headers must match the
   contract exactly; otherwise nothing is loaded.
2. **Dataset kind.** Synthetic or real (see above). Kinds are never mixed.
3. **Idempotency.** If a file's SHA-256 equals that of the table's latest
   successful load, it is **skipped** and logged as `skipped`. Re-running never
   duplicates data. A changed file is loaded as a new batch; earlier batches remain.
4. **Per-record validation** (`csv_reader.py`). The file is parsed with
   Python's `csv` module (quoted multi-line fields supported). A record is
   *rejected* (not loaded, stored in `etl_load_rejects` with its line number,
   reason and raw text) if it has the wrong number of fields, contains invalid
   UTF-8 bytes, has a value longer than 255 characters in a non-text column,
   or cannot be parsed.
5. **Reject limit.** If more than `--max-reject-ratio` (default 1%) of a
   file's records are rejected, the file is refused: the load is logged as
   `failed` with the reason and the rejects are kept as evidence.
6. **Atomic load.** Rows, rejects and the `succeeded` log entry are written in
   one transaction. Any failure rolls back the rows and is logged as `failed`.

`etl_load_log` records the table, file name, SHA-256, size, synthetic flag,
rows read/loaded/rejected, status, message and UTC start/finish times for
every attempt. Logging is **insert-only**: each attempt writes one complete
row with its final status (`succeeded`, `skipped` or `failed`) and is never
updated afterwards. The status `running` remains in the column type for
compatibility with logs written by earlier versions but is no longer used.

## Database connections

`localhost` and loopback addresses such as `127.0.0.1` are this computer. Every other
host counts as remote, even a name that leads back to this computer.

| | This computer | Remote server |
|---|---|---|
| Encryption | if the server offers it | required (TLS 1.2 or newer) |
| Certificate and host name | checked only with `OLIST_DB_SSL_CA` | always checked; no setting turns this off |
| Original Olist data | allowed | refused |
| Time limits | none while waiting for an answer | 10 seconds to connect, 5 minutes for an answer |

- The check comes before the login, so a server that fails it learns neither the user
  name nor the password.
- A server's certificate must come from an authority that this computer trusts. With
  `OLIST_DB_SSL_CA` (a PEM file) only the authorities in that file count. The certificate
  that MySQL makes for itself names no host, so it is not enough for a remote server.
- Every command connects through `db.make_engine`, which applies these rules; a test
  makes sure of it. `olist-check-config` shows which ones apply (`db.tls`).

## Database permissions

Three MySQL accounts with separate duties:

| Account | Template | Used by | Raw schema | Staging / warehouse |
|---|---|---|---|---|
| `olist_admin` | `config/mysql/create_admin_user.example.sql` | `olist-admin migrate` (schema set-up and migrations) | full table-level DDL and DML | full |
| `olist_app` | `config/mysql/create_app_user.example.sql` | `olist-pipeline`, tests; `olist-dashboard` for the check results | **SELECT, INSERT only** | full (rebuilt every run) |
| `olist_bi` (optional) | `config/mysql/create_bi_user.example.sql` | dashboards and reports; `olist-dashboard` for the KPIs | none | staging none, warehouse **SELECT only** |

- The pipeline user can **never UPDATE, DELETE, TRUNCATE, ALTER or DROP** raw
  source records or the raw load log. It can only append new loads, reject
  rows and log entries, which is all ingestion needs.
- In the disposable test raw schema `olist_test_raw` the pipeline user also
  has `CREATE`, `DROP` and `REFERENCES`, so the tests can create and reset
  their tables. Rows there are insert-only too (no UPDATE, DELETE or ALTER).
  A copy on a remote server stays, so `check-permissions` refuses `DROP` there.
- No account has global privileges or `GRANT OPTION`, and none can
  create or drop schemas. Schemas are created by `root` with
  `sql/setup/01_create_schemas.sql`.
- The KPI views run with the rights of the account that reads them
  (`SQL SECURITY INVOKER`), so a view never shows more than its reader may read.
- The templates are safe to re-run. `REVOKE IF EXISTS` (MySQL 8.0.30+)
  removes the broader raw rights that earlier versions of the app template
  granted.

### How an administrator performs schema changes

1. As `root`, run `sql/setup/01_create_schemas.sql` (new schemas only), then
   `config/mysql/create_admin_user.example.sql` with a strong password in
   place of `<ADMIN_PASSWORD>` (do not save the edited copy in the
   repository).
2. Run the migration as the administrator:
   ```text
   olist-admin migrate                          # real raw schema
   olist-admin migrate --schema-prefix olist_test   # test raw schema
   ```
   It reads `OLIST_DB_ADMIN_USER` (default `olist_admin`; `root` also works)
   and `OLIST_DB_ADMIN_PASSWORD` from the environment or `.env`, and otherwise
   prompts for the password without echoing it. It creates missing raw and
   audit tables and converts raw tables with an old collation. It is
   idempotent and never deletes rows. The admin password should be typed at
   the prompt; keep it in `.env` only on a disposable development database.
3. Apply `config/mysql/create_app_user.example.sql` (or re-apply it after
   an upgrade) to give the pipeline user its insert-only raw rights.
4. Verify:
   ```text
   olist-admin check-permissions
   olist-admin check-permissions --schema-prefix olist_test
   ```
   It reads `SHOW GRANTS` and reports every right on the raw schema beyond
   SELECT and INSERT, including global, wildcard-schema, table and
   single-column grants and roles that are not active. It also reports write
   access to the `mysql` system schema and `EXECUTE` in any schema, because
   both can lead to more rights on raw data. A grant it cannot interpret is an
   error, never ignored. It then probes `UPDATE` and `DELETE`
   with `WHERE 1 = 0` in a rolled-back transaction, which cannot change data.

If the pipeline finds missing raw tables or a wrong collation, it stops with
*"… needs an administrator … Run `olist-admin migrate`"* instead of changing
the schema itself. Any later change to raw table structure goes the same way:
edit the DDL (`ddl.py`, `sql/raw/`), then run `olist-admin migrate`.

In a Codespace or on a Linux development machine,
`scripts/cloud/setup_mysql_dev.sh` does steps 1 to 3 and also creates
`olist_bi`; it stores the generated passwords in the git-ignored `.env`.

## TiDB

The same code and SQL run on MySQL 8 and on TiDB; CI tests MySQL 8.0 and 8.4
and TiDB 7.5 and 8.5 with synthetic data. Once TiDB Cloud is
[set up](CLOUD_DATABASE.md), CI loads and checks a copy there too. What differs:

| Topic | On TiDB |
|---|---|
| Pipeline and read-only account | Use the templates in `config/tidb`. TiDB has no `REVOKE IF EXISTS`, and its `REVOKE ALL PRIVILEGES` leaves schema and table rights in place. So these templates create new accounts only and stop if the account exists. For TiDB Cloud, `setup_cloud.example.sql` in the same folder replaces them and `01_create_schemas.sql`; it has no schemas for original data. |
| Administrator account | `config/mysql/create_admin_user.example.sql` works; change `'localhost'` to the host you connect from. |
| CHECK constraints | Ignored by default. An administrator enables them with `SET GLOBAL tidb_enable_check_constraint = ON` **before** the staging tables are built. Otherwise `olist-pipeline stage` logs a warning that names every ignored constraint. |
| Row numbers | Every TiDB server hands out its own range of `AUTO_INCREMENT` numbers, so with several servers a newer row can get a lower one. The pipeline finds the latest load, staging run and check run by their number. Their three log tables therefore have the option `AUTO_ID_CACHE = 1`, which makes the numbers rise on all servers. For MySQL it is a comment. |
| SQL to avoid | `JSON_TABLE`, the collation `utf8mb4_0900_as_cs`, `CHECKSUM TABLE`, and aggregates inside the recursive part of a CTE. |
| Averages | Divide totals instead of using `AVG()`. TiDB rounds the average once before `ROUND()` does, so the last digit can differ from MySQL. |
| Account rights (8.5) | **Do not rely on them to keep data secret.** TiDB 8.5.8 answers some counting queries on tables that an account may not read, and enough of these can reveal values. Store nothing on such a server that any of its accounts must not see. MySQL 8.0, MySQL 8.4 and TiDB 7.5 refuse these queries. |

`OLIST_DISPOSABLE_DB=1` tells `scripts/ci/provision_database.py` and one
destructive permission test that the server is a throwaway. **Never set it on
a machine whose database holds real data.** The script also refuses any server
that is not local, or that already has a schema or project account of its own.
The test also refuses any server that this script did not provision (it looks
for the schema `olist_disposable`).

## Step D: staging (cleaning)

`staging.py` reads the latest successful raw load of every table, applies the
rules in [CLEANING_RULES.md](CLEANING_RULES.md), and in one transaction
rebuilds the staging tables and writes the issues (each traced to its raw
record), quarantine, exact-duplicate groups, cleaning audit and row
reconciliation. Staging tables declare primary keys, foreign keys
(the enforced relationships), CHECK constraints (zip format, coordinate
ranges, non-negative amounts, review score 1–5) and indexes on join columns.

## Step E: data quality

See [DATA_QUALITY.md](DATA_QUALITY.md). 156 checks run across the three
layers, covering not-null, uniqueness, referential integrity, accepted values,
ranges, dates, duplicates, row-count reconciliation (raw → staging →
warehouse) and sum reconciliation.

## Step F: warehouse

See [DIMENSIONAL_MODEL.md](DIMENSIONAL_MODEL.md) for the star schema and
[KPIS.md](KPIS.md) for the KPI views on top of it.

## Windows instructions (original dataset)

Prerequisites: the set-up in the main [README](../README.md) (virtual
environment, MySQL 8, `.env` with `OLIST_DB_PASSWORD` and
`OLIST_RAW_DATA_DIR`).

1. **Create the schemas and accounts** (MySQL Workbench, as `root`). Run
   `sql\setup\01_create_schemas.sql`, then
   `config\mysql\create_admin_user.example.sql` and
   `config\mysql\create_app_user.example.sql` (and, for a dashboard,
   `config\mysql\create_bi_user.example.sql`), each with its own strong
   password (do not save the edited copies in the repository). All scripts
   are safe to re-run. They cover the three project schemas and the three
   `olist_test_*` schemas. If an earlier version created `olist_dw`, it is
   no longer used and can be dropped.
   Then create the raw tables as the administrator (you are prompted for the
   admin password) and verify the pipeline user's rights:
   ```powershell
   olist-admin migrate
   olist-admin migrate --schema-prefix olist_test
   olist-admin check-permissions
   ```
2. **Check the configuration and the files**:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   olist-check-config
   olist-check-sources
   ```
3. **Profile, then run the pipeline**:
   ```powershell
   olist-pipeline profile
   olist-pipeline run
   ```
   Reports are written to `reports\` (git-ignored). Re-running `olist-pipeline
   run` is safe: unchanged files are skipped and staging and the warehouse are
   rebuilt.
4. **Try it on synthetic data first** (separate schemas, never mixed with the real data):
   ```powershell
   olist-pipeline run --sample --schema-prefix olist_test
   ```
5. **Tests**:
   ```powershell
   pytest                    # unit + MySQL integration tests (olist_test_* schemas)
   pytest -m real_data       # contract and reader checks on the original files
   ```

The full real-data run (1,550,922 raw rows) took about 90 seconds in
the Linux development database; Windows timings will differ.

### Inspecting a run

```sql
SELECT table_name, status, rows_read, rows_loaded, rows_rejected, message
FROM olist_raw.etl_load_log ORDER BY load_id DESC LIMIT 18;

SELECT * FROM olist_staging.staging_table_stats
WHERE run_id = (SELECT MAX(run_id) FROM olist_staging.staging_run_log);

SELECT status, COUNT(*) FROM olist_staging.dq_check_results
WHERE dq_run_id = (SELECT MAX(dq_run_id) FROM olist_staging.dq_run_log)
GROUP BY status;
```

## Limitations

- Every pipeline step loads whole tables into memory (pandas). This is
  sized for the Olist dataset (about 126 MB of CSV); much larger inputs are
  out of scope.
- The raw layer keeps every distinct file version. There is no automatic
  pruning of old batches.
- `record_issues`, `quarantine` and `duplicate_groups` describe the latest
  staging run only.
  The counts per run are kept in `cleaning_audit` and `staging_table_stats`.
- Surrogate keys are stable for identical input but not across data versions.
- Timestamps are local Brazil time without a time zone, as in the source.
