# Olist Logistics & Business Intelligence Analytics

An end-to-end analytics project on the
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce).
It covers:

- **Python ETL**: profile, validate, load and clean the nine source CSVs.
- **MySQL 8 warehouse**: raw, staging and warehouse layers, ending in a star schema.
- **Data quality**: 156 automated checks with Markdown/JSON reports.
- **SQL analytics**: logistics and business KPIs exposed as views.
- **Web dashboard**: one interactive page with the KPIs of the synthetic sample:
  choose months, compare states and sellers, open the orders behind a KPI and save
  them as CSV. CI builds it
  as a [download](docs/DASHBOARD.md#open-the-page-from-ci).
- **Exploratory analysis in Python**: `olist-eda` writes a report, charts and business
  insights, and separates verified findings from hypotheses ([docs/EDA.md](docs/EDA.md)).
- **Power BI**: an interactive report for managers on top of the warehouse, stored as text
  files without data ([docs/POWERBI.md](docs/POWERBI.md)).

> **Status: Phase 3 (Power BI and insights) is under way.** Done: the three-layer
> MySQL pipeline with cleaning, audit trail, data-quality checks and star schema
> (Phase 1, [docs/DATA_ENGINEERING.md](docs/DATA_ENGINEERING.md)), the KPI views
> ([docs/KPIS.md](docs/KPIS.md)), an interactive web dashboard on synthetic data
> ([docs/DASHBOARD.md](docs/DASHBOARD.md)), the exploratory analysis
> ([docs/EDA.md](docs/EDA.md)) and the Power BI report
> ([docs/POWERBI.md](docs/POWERBI.md)), which is checked with synthetic data only and not
> yet with MySQL on the owner's computer. The dashboard is not online:
> [public hosting is deferred](docs/DASHBOARD.md#public-hosting-is-deferred). A copy of
> the synthetic sample in TiDB Cloud is deferred too; nothing needs it
> ([docs/CLOUD_DATABASE.md](docs/CLOUD_DATABASE.md)).

## Architecture

```
 Original Olist CSVs (local only, never in Git) │ synthetic sample (data/sample)
            │
            ▼
 ┌──────────────────────────────┐  profiling, header contract, per-record
 │ Python pipeline (src/)       │  validation, SHA-256 idempotency, rejects
 └──────────────┬───────────────┘
                ▼
 MySQL  olist_raw        1 table per CSV, values exactly as read + load audit
                ▼  cleaning rules, issues, quarantine, reconciliation
 MySQL  olist_staging    typed, keyed, standardised tables + run/DQ audit
                ▼  SQL transforms
 MySQL  olist_warehouse  star schema (4 dimensions, 4 facts) + 10 KPI views
                ▼
 data-quality checks on all layers ─► reports/
                ▼  only if none failed, and only for synthetic data
 web dashboard  one page built from one data file (dashboard/ ─► site/)

 MySQL  olist_warehouse ─► Power BI Desktop on your computer (powerbi/, read-only account)
```

Synthetic data and tests use separate schemas (`olist_test_raw`,
`olist_test_staging`, `olist_test_warehouse`), so they never mix with the real data.

## Repository layout

```
├── .devcontainer/         browser development with GitHub Codespaces
├── .github/workflows/     CI: lint, types, tests on MySQL 8 and TiDB, cloud copy
├── config/                account templates for MySQL and TiDB (no secrets)
├── dashboard/             the web page: template, style and scripts
├── data/
│   ├── raw/               ORIGINAL Olist CSVs go here (git-ignored)
│   ├── processed/         intermediate outputs (git-ignored)
│   ├── exports/           your own CSV exports (git-ignored)
│   └── sample/            SYNTHETIC test data (committed, clearly labelled)
├── docs/                  dataset, data engineering, cleaning rules, data quality,
│   │                      data dictionary, dimensional model, KPIs, EDA, dashboard,
│   │                      Power BI, cloud database
│   └── reports/           example reports from the SYNTHETIC sample
├── notebooks/             your own notebooks (empty)
├── powerbi/               Power BI project (text files, no data) and measure list
├── scripts/
│   ├── ci/                provision a throwaway test database, verify the
│   │                      reports, the dashboard, Power BI and the cloud copy
│   ├── cloud/             disposable development database on Linux
│   └── windows/           PowerShell set-up for local development
├── sql/
│   ├── setup/             schema creation (run once as admin)
│   ├── raw/               load-audit tables (raw tables come from ddl.py)
│   ├── staging/           staging and audit tables
│   └── warehouse/         star-schema tables, loads and KPI views
├── src/olist_analytics/   Python package
│   ├── config.py          typed settings from .env / environment
│   ├── db.py              engine factory, SQL rendering, bulk insert
│   ├── schemas.py         contract for the 9 source CSV files
│   ├── source_files.py    header validation (+ CLI)
│   ├── synthetic.py       deterministic synthetic data generator (+ CLI)
│   ├── csv_reader.py      validating CSV reader (per-record rejects)
│   ├── profiling.py       dataset profiling report (+ CLI)
│   ├── ddl.py             raw-table DDL generated from the contract
│   ├── ingestion.py       files → raw layer (idempotent, audited)
│   ├── cleaning.py        cleaning rules (pure pandas)
│   ├── staging.py         raw → staging, issues, quarantine, audit
│   ├── warehouse.py       staging → star schema and KPI views
│   ├── quality.py         data-quality checks and reports
│   ├── pipeline.py        `olist-pipeline` CLI
│   ├── kpi_export.py      KPIs of a checked, synthetic run for the dashboard
│   ├── kpi_ranges.py      the KPI views for any range of months
│   ├── dashboard.py       `olist-dashboard` CLI: builds the web page
│   ├── eda/               `olist-eda` CLI: exploratory analysis, charts, insights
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
| Power BI Desktop | latest | only for the Power BI report; Windows only; needs the [MySQL connector](powerbi/README.md) |
| Git | any recent | |

## Browser set-up (GitHub Codespaces, synthetic data only)

Nothing to install: the container has Python, MySQL 8 and the synthetic sample.

1. On GitHub, choose **Code → Codespaces → Create codespace**. The editor opens
   when `.devcontainer/setup.sh` has finished. It generates the database
   passwords and stores them in the codespace's own `.env`.
2. In the terminal:
   ```bash
   .venv/bin/python scripts/ci/verify_kpis.py    # the KPIs equal the committed report
   .venv/bin/olist-dashboard                     # build the dashboard from the sample
   .venv/bin/python -m http.server --bind 127.0.0.1 --directory site 8000
   ```
   The editor offers to open the dashboard in your browser. Only you can open it
   there, because forwarded ports are private by default. Ctrl+C stops the server.
3. `.venv/bin/python -m pytest` runs all tests, including MySQL. They empty the test
   schemas. Load the sample again with
   `.venv/bin/olist-pipeline run --sample --schema-prefix olist_test`.

**Never upload the original Olist files to a codespace.** The pipeline would not
find them: `OLIST_RAW_DATA_DIR` points to a folder that does not exist there.

**Cost.** A personal GitHub account has 120 core-hours and 15 GB-months of storage
free each month, which is 60 hours on the 2-core machine. Without a payment method
GitHub stops codespaces when that is used up; with one, set a $0 Codespaces budget
that stops usage. A codespace stops by itself after 30 minutes without activity.
GitHub deletes it after 30 unused days, so push your work.
See [GitHub's billing page](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces).

## Windows set-up (local, full dataset)

1. **Clone and create the environment** (PowerShell, from the project root):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\setup_dev.ps1
   .\.venv\Scripts\Activate.ps1
   ```
2. **Create the database** in MySQL Workbench as `root`:
   - run `sql\setup\01_create_schemas.sql`;
   - open `config\mysql\create_admin_user.example.sql`, replace
     `<ADMIN_PASSWORD>` and run it;
   - open `config\mysql\create_app_user.example.sql`, replace
     `<STRONG_PASSWORD>` and run it. **Do not save the edited files inside the
     repository.**
   - create the raw tables as the administrator (prompts for its password):
     `olist-admin migrate` and `olist-admin migrate --schema-prefix olist_test`.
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
5. **Run the pipeline** (see [docs/DATA_ENGINEERING.md](docs/DATA_ENGINEERING.md)):
   ```powershell
   olist-pipeline run --sample --schema-prefix olist_test   # synthetic, test schemas
   olist-pipeline run                                       # original data
   ```

## Linux set-up (synthetic data only)

```bash
python -m venv .venv && . .venv/bin/activate
pip install --only-binary=:all: --require-hashes -r requirements.lock
pip install --no-deps --no-build-isolation -e .
git config core.hooksPath .githooks          # enable the pre-commit guard
sudo bash scripts/cloud/setup_mysql_dev.sh   # optional disposable MySQL; writes .env
pytest
olist-pipeline run --sample --schema-prefix olist_test
olist-dashboard                              # the page: site/index.html
```

## Power BI report

`powerbi/olist.pbip` answers questions about sales, delivery, customers, sellers and
products, with filters that all pages share. It holds no data: open it in Power BI
Desktop on Windows and load your own warehouse.

- [docs/POWERBI.md](docs/POWERBI.md): the pages, how to read the numbers, what is checked
- [powerbi/README.md](powerbi/README.md): install, connect, refresh, what never to commit
- [docs/POWERBI_MODEL.md](docs/POWERBI_MODEL.md) and [powerbi/measures.md](powerbi/measures.md):
  tables and measures
- [Management insights](docs/reports/management_insights_synthetic.md): an example report
  from the SYNTHETIC sample

## Continuous integration

The same checks on your own machine: `python ci/local.py ci-full` ([how it works](docs/LOCAL_TESTING.md)).

`.github/workflows/ci.yml` runs on every pull request, on **synthetic data
only**. These jobs use no secrets and no cloud services:

- ruff, strict mypy and the repository guard;
- unit tests on Python 3.11, 3.12 and 3.13 (Linux), and on Windows after
  running `scripts\windows\setup_dev.ps1`;
- on MySQL 8.0, MySQL 8.4, TiDB 7.5 and TiDB 8.5: the account templates,
  `olist-admin migrate`, the insert-only check, the full pipeline, all 156
  data-quality checks, every KPI view (both reports must be byte-identical to
  the committed ones), the dashboard, the exploratory analysis (its reports must equal
  the committed ones, too) and the integration tests. A failed check
  stops the job before the dashboard is built. Chrome must then show exactly the
  committed numbers. A skipped database test fails the job;
- the Codespaces container: its set-up script and the integration tests in it;
- a check that GitHub gives the passwords of the cloud copy to the base branch only.

On the base branch, one more job follows if all of these have passed. It loads the
same sample into TiDB Cloud and fails if any KPI differs from MySQL 8. No other job
gets a secret. Until the database is
[set up](docs/CLOUD_DATABASE.md), GitHub skips this job.

A second workflow, `.github/workflows/powerbi.yml`, opens the Power BI project with the
synthetic sample in Power BI Desktop on Windows and compares its numbers with SQL
([How the numbers are checked](docs/POWERBI.md#how-the-numbers-are-checked)).

Dependencies are installed from `requirements.lock`, which pins every version
and hash for Python 3.11 – 3.13 on Windows and Linux. Only prebuilt wheels are
accepted, so installing them never runs unpinned build tools. The command to
regenerate it is at the top of `requirements.in`.

CI publishes nothing. It keeps the dashboard from the MySQL 8.4 job as a download
([Open the page from CI](docs/DASHBOARD.md#open-the-page-from-ci)).

## Everyday commands

| Command | Purpose |
|---|---|
| `olist-check-config` | Show the effective configuration (secrets masked) |
| `olist-check-sources [DIR]` | Validate CSV headers against the contract |
| `olist-generate-sample` | Regenerate the synthetic sample (byte-identical) |
| `olist-pipeline profile` | Profile the nine files (Markdown + JSON report) |
| `olist-pipeline run` | Load raw → staging → warehouse with its KPI views, then run the data-quality checks |
| `olist-pipeline <step>` | Run one step: `init-db`, `ingest`, `stage`, `warehouse` or `quality` |
| `olist-dashboard` | Build the web page with the KPIs of the synthetic sample in `site/` |
| `olist-eda` | Explore the warehouse: report, insights and charts (`--schema-prefix olist_test` for the sample) |
| `olist-admin migrate` | Administrator: create or migrate the raw tables |
| `olist-admin check-permissions` | Verify the pipeline user cannot change raw records |
| `olist-check-repo` | Check staged files for original data, real reports, credentials and artefacts (`--all`: whole tree) |
| `pytest` | Run all tests; integration and real-data tests skip when not configured |
| `pytest -m integration` | MySQL tests only (in the `olist_test_*` schemas) |
| `pytest -m real_data` | Check the original files only |
| `ruff check . && ruff format --check .` | Lint and check formatting (PEP 8) |
| `mypy` | Strict type checking |

## Data and security policy

- **The original dataset is never committed.** `.gitignore` blocks the
  original file names, `data/raw/`, archives and `.pbix` files, which embed
  data. Because `.gitignore` can be bypassed (`git add -f`, renamed files,
  other folders), a **pre-commit guard** (`.githooks/pre-commit`, which runs
  `olist-check-repo`) also inspects every staged file by name and content.
  It refuses: Olist source files by name or header anywhere outside
  `data/sample`; sample files whose SHA-256 differs from the synthetic
  fingerprints; archives, Power BI files with data, database files and SQL dumps; generated
  reports outside `docs/reports/*_synthetic.*` or not labelled SYNTHETIC;
  `.env` files, keys and literal passwords (including the values in your
  local `.env`); virtual environments, caches, logs, the built dashboard and
  local data folders; and files over 5 MB. Enable it once per clone with
  `git config core.hooksPath .githooks` (the Windows set-up script does this).
  The test suite runs the same checks over the whole working tree.
- **The synthetic sample is for testing only.** It is randomly generated,
  labelled in its folder and its manifest, and never used for insights.
- **No credentials in code.** Settings come from `.env` (git-ignored) or
  environment variables. The template holds only placeholders, and the code
  refuses to connect with the placeholder password. Passwords are masked in
  every `repr`, log and CLI output. The two logins of the cloud copy are GitHub
  secrets that only the base branch can use; they open synthetic data only.
- **Least privilege.** The pipeline user only has rights on the project
  schemas (three real, three test). In the raw schema it can only SELECT and
  INSERT, so raw source records can never be updated or deleted. Schema
  changes run under a separate administrator account (`olist-admin migrate`).
  Dashboards use a third, read-only account that is only granted the warehouse. See
  [Database permissions](docs/DATA_ENGINEERING.md#database-permissions), and
  [TiDB](docs/DATA_ENGINEERING.md#tidb) for its limits on that database.
- **Checked connections.** A connection to a database on another computer must be
  encrypted, and the server must prove its name with a valid certificate before it
  learns the user name or the password. No setting turns this off, and the pipeline
  refuses to send original data there. See
  [Database connections](docs/DATA_ENGINEERING.md#database-connections).
- **Reports from real data stay local.** `reports/` is git-ignored. Only the
  synthetic example reports in `docs/reports/` are committed.
- **The web dashboard only shows synthetic data.** `olist-dashboard` reads only the
  test schemas, stops unless their data is marked synthetic and every check ran
  without a failure, and labels the page.
- **Safe identifiers.** Schema names are validated before they are used in
  SQL.

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 0 | Environment inspection and plan | ✅ |
| 1 | Project foundation; profiling, raw/staging/warehouse layers, cleaning, data quality, dimensional model | ✅ |
| 2 | KPI views, read-only account and browser development | ✅ |
| 2 | Web dashboard on synthetic data, built and checked in CI | ✅ |
| 2 | Interactive dashboard: months, trends, details, CSV | ✅ |
| 2 | Public hosting of the dashboard | deferred |
| 2 | Checked connections to remote databases and a guide for the cloud database | ✅ |
| 2 | Cloud database with a weekly run | deferred |
| 2 | Python exploratory data analysis: report, charts and insights | ✅ |
| 3 | Power BI model, measures and pages; example insights report, on synthetic data | ✅ |
| 3 | Power BI with MySQL and the original data, on the owner's computer | ⏳ |

## Dataset attribution and licence

Data: *Brazilian E-Commerce Public Dataset by Olist*, published on
[Kaggle](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) under
**CC BY-NC-SA 4.0**. See [`docs/DATASET.md`](docs/DATASET.md) for attribution,
licence terms and handling rules.

Code licence: the original project code, SQL, scripts and documentation are released
under the [MIT License](LICENSE). The MIT licence does **not** apply to the Olist
dataset, which this project does not own and does not include.
