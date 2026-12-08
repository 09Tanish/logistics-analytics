# Olist Logistics & Business Intelligence Analytics

An end-to-end analytics project on the
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce).
It covers:

- **Python ETL**: extract, validate and clean the nine source CSVs.
- **MySQL 8 warehouse**: a raw staging layer, then a star schema.
- **SQL analytics**: logistics and business KPIs exposed as views.
- **Power BI**: dashboards on top of the warehouse views.

> **Status: Phase 1 (project foundation).** This phase delivers the repository
> structure, configuration, source-file contract, synthetic test data and
> tooling. The ETL, the warehouse model, the analytics and the dashboards
> come in later phases.

## Architecture

```
 Original Olist CSVs (local only, never in Git)
            │
            ▼
 ┌──────────────────────┐    contract check: headers, types, keys
 │ Python ETL (src/)    │──► schemas.py / source_files.py
 │ extract → validate → │
 │ clean → load         │
 └──────────┬───────────┘
            ▼
 ┌──────────────────────┐    ┌──────────────────────────────┐
 │ MySQL  olist_raw     │──► │ MySQL  olist_dw              │
 │ 1 table per CSV      │SQL │ star schema + vw_* KPI views │
 └──────────────────────┘    └──────────────┬───────────────┘
                                            ▼
                                 Power BI Desktop (Windows)
```

## Repository layout

```
├── config/mysql/          MySQL templates (least-privilege user, no secrets)
├── data/
│   ├── raw/               ORIGINAL Olist CSVs go here (git-ignored)
│   ├── processed/         intermediate outputs (git-ignored)
│   ├── exports/           CSV exports for BI fallback (git-ignored)
│   └── sample/            SYNTHETIC test data (committed, clearly labelled)
├── docs/                  dataset attribution, licence, data contract
├── notebooks/             exploratory analysis (later phase)
├── powerbi/               Power BI templates and DAX docs (later phase)
├── scripts/
│   ├── cloud/             disposable Linux dev DB set-up
│   └── windows/           PowerShell set-up for local development
├── sql/
│   └── setup/             schema creation (run once as admin)
├── src/olist_analytics/   Python package
│   ├── config.py          typed settings from .env / environment
│   ├── db.py              SQLAlchemy engine factory
│   ├── schemas.py         contract for the 9 source CSV files
│   ├── source_files.py    header validation (+ CLI)
│   ├── synthetic.py       deterministic synthetic data generator (+ CLI)
│   └── logging_utils.py
├── tests/                 unit tests, plus integration tests (MySQL) and
                           real-data tests that are skipped unless configured
└── LICENSE                MIT (project code only; not the Olist dataset)
```

## Prerequisites

| Tool | Version | Notes |
|---|---|---|
| Python | 3.11 – 3.13 | the `py` launcher on Windows |
| MySQL Server | 8.0+ | with MySQL Workbench for admin tasks |
| Power BI Desktop | latest | Windows only; needs the MySQL connector (later phase) |
| Git | any recent | |

## Windows set-up (local, full dataset)

1. **Clone and create the environment** (PowerShell, from the project root):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\setup_dev.ps1
   .\.venv\Scripts\Activate.ps1
   ```
2. **Create the database** in MySQL Workbench as `root`:
   - run `sql\setup\01_create_schemas.sql`;
   - open `config\mysql\create_app_user.example.sql`, replace
     `<STRONG_PASSWORD>` and run it. **Do not save the edited file inside the
     repository.**
3. **Configure** `.env`, which the set-up script created from `.env.example`:
   ```ini
   OLIST_DB_PASSWORD=<the password from step 2>
   OLIST_RAW_DATA_DIR=C:\path\to\your\olist\csv\folder
   ```
   You can also copy the nine CSVs into `data\raw\` and keep the default.
4. **Verify**:
   ```powershell
   olist-check-config          # prints settings; the password is masked
   olist-check-sources         # checks the 9 original files against the contract
   pytest                      # unit tests + MySQL + real-data checks
   ```

## Cloud / Linux set-up (synthetic data only)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
sudo bash scripts/cloud/setup_mysql_dev.sh   # optional disposable MySQL; writes .env
pytest
```

## Everyday commands

| Command | Purpose |
|---|---|
| `olist-check-config` | Show the effective configuration (secrets masked) |
| `olist-check-sources [DIR]` | Validate CSV headers against the contract |
| `olist-generate-sample` | Regenerate the synthetic sample (byte-identical) |
| `pytest` | Run all tests; integration and real-data tests skip when not configured |
| `pytest -m integration` | MySQL smoke tests only |
| `pytest -m real_data` | Check the original files only |
| `ruff check . && ruff format --check .` | Lint and check formatting (PEP 8) |
| `mypy` | Strict type checking |

## Data and security policy

- **The original dataset is never committed.** `.gitignore` blocks the
  original file names, `data/raw/`, archives and `.pbix` files, which embed
  data.
- **The synthetic sample is for testing only.** It is randomly generated,
  labelled in its folder and its manifest, and never used for insights.
- **No credentials in code.** Settings come from `.env` (git-ignored) or
  environment variables. The template holds only placeholders, and the code
  refuses to connect with the placeholder password. Passwords are masked in
  every `repr`, log and CLI output.
- **Least privilege.** The pipeline user only has rights on the two project
  schemas, and Power BI can use a separate read-only user.
- **Safe identifiers.** Schema names are validated before they are used in
  SQL.

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 0 | Environment inspection and plan | ✅ |
| 1 | Project foundation (this phase) | ✅ |
| 2 | Data profiling and quality rules | ⏳ |
| 3 | MySQL raw layer, star schema, idempotent loading | ⏳ |
| 4 | Logistics SQL analytics (delivery time, OTD, freight, routes) | ⏳ |
| 5 | BI SQL analytics (revenue, cohorts, RFM, reviews, sellers) | ⏳ |
| 6 | Python EDA and statistics | ⏳ |
| 7 | Power BI model, DAX measures, dashboards | ⏳ |
| 8 | Testing, documentation, insights report | ⏳ |

## Dataset attribution and licence

Data: *Brazilian E-Commerce Public Dataset by Olist*, published on
[Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) under
**CC BY-NC-SA 4.0**. See [`docs/DATASET.md`](docs/DATASET.md) for attribution,
licence terms and handling rules.

Code licence: the original project code, SQL, scripts and documentation are released
under the [MIT License](LICENSE). The MIT licence does **not** apply to the Olist
dataset, which this project does not own and does not include.
