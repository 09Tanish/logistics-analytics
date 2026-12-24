# sql/

SQL scripts for MySQL 8.0+ and TiDB 7.5+. The pipeline (`olist-pipeline`) runs them in
numeric order within each folder; only `setup/` is run by hand.

| Folder | Purpose | Run by | Re-runnable |
|---|---|---|---|
| `setup/` | Create the three project schemas and the three `olist_test_*` schemas (utf8mb4) | MySQL admin, once | yes (`IF NOT EXISTS`) |
| `raw/` | Load-audit tables `etl_load_log`, `etl_load_rejects`. The nine raw tables are generated from the contract by `src/olist_analytics/ddl.py`. | `olist-admin migrate` (administrator) | yes |
| `staging/` | `00`: persistent run, cleaning and DQ audit tables. `01`: typed staging tables, issues and quarantine (dropped and re-created on every staging run). | `olist-pipeline stage` | yes |
| `warehouse/` | `01`: star-schema tables. `02`: dimensions. `03`: facts. `04`: KPI views. Rebuilt on every run. | `olist-pipeline warehouse` | yes |

Conventions:

- Scripts outside `setup/` never name a schema. They use the placeholders
  `{{raw}}`, `{{staging}}` and `{{warehouse}}`, which the pipeline replaces with
  the configured (validated, back-quoted) schema names. So the same scripts
  serve the real schemas and the `olist_test_*` schemas.
- Statements end with `;` at the end of a line, and `--` comments take a whole line.
- No credentials appear in any script. Accounts are created from the templates in
  `config/mysql`: `create_app_user.example.sql` (pipeline, insert-only on raw),
  `create_admin_user.example.sql` (migrations) and
  `create_bi_user.example.sql` (dashboards, read-only on the warehouse).
- `setup/01_create_schemas.sql` uses the default schema names. If you change
  them in `.env`, update that script and the grants to match.
- Scripts must run on both MySQL and TiDB. See
  [TiDB](../docs/DATA_ENGINEERING.md#tidb) for the features to avoid.
- [KPIS.md](../docs/KPIS.md) defines every KPI and says how to change one.
