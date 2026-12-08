# sql/

SQL scripts for MySQL 8.0+, run in numeric order within each folder.

| Folder | Purpose | Run as | Phase |
|---|---|---|---|
| `setup/` | Create the `olist_raw` and `olist_dw` schemas (utf8mb4) | MySQL admin, once | 1 |
| `raw/` | Staging tables that mirror the source CSVs | `olist_app` | 3 |
| `dw/` | Star-schema tables and transforms | `olist_app` | 3 |
| `views/` | `vw_*` reporting views consumed by Power BI | `olist_app` | 4–5 |
| `analysis/` | Ad-hoc analytical queries | any read user | 4–5 |

Conventions:

- Every script can be re-run safely (`IF NOT EXISTS`, `CREATE OR REPLACE VIEW`).
- No credentials appear in any script. User creation lives in
  `config/mysql/create_app_user.example.sql` as a template.
- Schema names are the defaults `olist_raw` and `olist_dw`. If you change them
  in `.env`, update `setup/01_create_schemas.sql` to match.
