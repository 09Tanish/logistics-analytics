# Dashboard

One interactive web page with the KPIs of the **synthetic** sample. Its numbers are random
test data and say nothing about the real Olist business; a notice that stays at
the top of the page says so.

The page is **not online**; [public hosting is deferred](#public-hosting-is-deferred).
You can open the page that CI built, or build it yourself.

## What you can do on it

| | |
|---|---|
| **Choose months** | From and to, or a quick choice such as "Last 6 months". Everything follows except the data checks. Months are months of purchase |
| **Follow the trend** | Share on time, late orders, delivery time or delay, month by month |
| **Compare states and sellers** | By share on time, late orders, orders, time or item value |
| **Look into late deliveries and order status** | Early and late results, time per stage, and the orders of each status by month |
| **Open the details** | Click a KPI, bar, month, status cell or blue name to list the orders, items or payments behind it. Filter, search and sort the list |
| **Save a CSV file** | **Download CSV** above any table saves the rows that it lists, with every column of the view |

Back undoes a choice. The address keeps the months and the open details, so a reload
or a copied address shows the same thing.

## Open the page from CI

Every successful CI run keeps the page that its MySQL 8.4 job built and checked:

1. Sign in to GitHub and open the newest run in the list of
   [successful runs on the base branch](https://github.com/09Tanish/logistics-analytics/actions/workflows/ci.yml?query=branch%3Afeature%2Fphase-1-foundation+is%3Asuccess).
2. Under **Artifacts** at the bottom, choose `index.html` and open the file in a
   browser. It is complete and needs no internet connection.

GitHub deletes it after 90 days. **Actions → CI → Run workflow** makes a new one.
The repository is public, so anyone signed in to GitHub can download the page.

## Build and open it

```bash
olist-pipeline run --sample --schema-prefix olist_test    # load the sample and run the checks
olist-dashboard                                           # write the page to site/
python -m http.server --bind 127.0.0.1 --directory site 8000
```

In a codespace, the editor then offers to open the page in your browser. Keep the
port private, which is the default: only you can open it, signed in to GitHub. On
your own computer you can also open `site/index.html` straight from the disk.

`olist-dashboard` needs the read-only account
([Database permissions](DATA_ENGINEERING.md#database-permissions)) and its password
in `OLIST_DB_BI_PASSWORD`. A codespace has both.

## When it refuses

`olist-dashboard` reads only the `olist_test_*` schemas; there is no option for
others. It stops with exit code 1 and writes nothing unless

- the latest staging run succeeded and its data is **synthetic**;
- all 156 data-quality checks ran on that run and **none failed**. Warnings are
  allowed, and the page lists them;
- no other pipeline run finished while it was reading.

The files of an earlier, good run stay as they are.

One change it cannot see: a warehouse that was rebuilt on its own after the checks
(`olist-pipeline warehouse`, for example after a change to its SQL). Use
`olist-pipeline run`, which rebuilds it and then checks it, as CI does.

## What it writes

| File in `site/` | Content |
|---|---|
| `index.html` | The page with its style, script and data inside |
| `kpis.json` | The same data as a file |

| Key in `kpis.json` | Content |
|---|---|
| `dataset` | Always `SYNTHETIC sample data (not real Olist data)` |
| `run_finished_at_utc` | When the data-quality checks of this run finished |
| `database` | For example `MySQL 8.0` |
| `checks` | How many checks ran (`total`) and how many `passed`, `failed` or gave `warnings` |
| `warnings` | Each check that gave a warning: `check_id`, `description` and `violations` |
| `kpis` | The rows of every [KPI view](KPIS.md) for all months. `null` means that there is nothing to divide by; the page shows "–" |
| `ranges` | The rows of the KPI views for every range of whole months, such as `2017-01/2017-03` |
| `details` | The rows of the views `detail_orders`, `detail_items` and `detail_payments` |

Git ignores `site/`, and the repository guard blocks it.

## Where the numbers come from

The page calculates no KPI. For each range of months, the database runs the SELECT of
each KPI view on only the orders of these months (`src/olist_analytics/kpi_ranges.py`),
and the export stores the result. The definitions therefore exist once, in
`sql/warehouse/04_kpi_views.sql`, and a ratio of three months divides the totals of
these three months. The page only chooses, sorts, counts listed rows and draws.

This keeps the page a single file that needs no server and no database. The price is its
size: about 2 MB for the 20 months of the sample (210 ranges). Ranges grow with the
square of the number of months and details with the number of orders, so this suits a
sample and not the full dataset.

## Which account reads what

| Account | Reads |
|---|---|
| `olist_bi` | Every KPI and every order on the page. It can only see the warehouse |
| `olist_app` | The state of the latest run and its check results. They are in the staging schema, which `olist_bi` cannot see |

The files contain no password, user name or server address.

## The page

`dashboard/` holds the template, the style and the scripts: plain HTML, CSS and
JavaScript without libraries. `olist-dashboard` joins the scripts into one.

| File | Content |
|---|---|
| `format.js` | How numbers, dates and names appear, and the heading of every column |
| `elements.js` | Building blocks: elements, messages, the tooltip, reading a chart by pointer or key |
| `data.js` | The data, the chosen months and the address |
| `charts.js`, `tables.js` | Charts, tables and CSV files |
| `details.js` | The orders, items or payments behind a KPI |
| `app.js` | The sections of the page |

- It loads nothing. Its security policy (CSP) allows its own style and script and
  blocks everything else.
- Data is always inserted as text, never as HTML.
- Numbers have the digits of the KPI views, which round once. Only the amounts
  beside bars and in the tiles at the top leave out the cents; the tables show them.
- Every chart has a table with its numbers. You can read a chart with a mouse, by
  touch or with the keyboard (Tab, arrow keys, Enter for the details, Esc). On a
  touch screen, the first tap reads a value and the second opens the details.
- It follows the light or dark setting of your device and adapts to phones, tablets and
  desktops.
- It says when it is loading, when a choice matches nothing, and when its data is
  damaged. If one section fails, the others still work.
- In a CSV file, text that a spreadsheet would run as a formula gets a leading `'`.

## How it is checked

- On MySQL 8.0, MySQL 8.4, TiDB 7.5 and TiDB 8.5, CI builds the page after the
  data-quality checks; a failed check ends the job before that. Then
  `python scripts/ci/verify_dashboard.py site` opens the page in Chrome without
  a network: with all months, with some, and with details open. It passes only if the
  data equals the committed reports, the listed orders, items and payments add up to
  the KPIs of every range, the browser reports no error, and every headline number,
  bar and table cell equals the data. The script also takes the address of a page
  that is online.
- `tests/kpi_model.py` calculates every KPI of all 210 ranges again in plain Python.
  The integration tests compare it with all four databases.
- `tests/test_dashboard_interaction.py` uses the page in Chrome: choices, details,
  filters, CSV files, keyboard, touch, error messages and four screen sizes.
- The tests plant mistakes. A failed check, data that is not synthetic or checks
  that did not run must stop the build. A page with a wrong number, no notice or
  an altered script must not pass.

## Public hosting is deferred

CI tried to publish the page with GitHub Pages on 25 December 2026. GitHub refused
with error 404 because Pages is not enabled for this repository. The workflow's own
token may not enable it; an administrator of the repository has to. The publishing
jobs were therefore removed, so that CI does not fail because of them.

To resume:

1. Choose **GitHub Actions** under **Settings → Pages → Build and deployment → Source**.
2. Restore the jobs `publish` and `online`, and the steps that hand the page over,
   from [`ci.yml` in commit 5d4198d](https://github.com/09Tanish/logistics-analytics/blob/5d4198d985f53abe8dd859567c0a6078da9b57db/.github/workflows/ci.yml),
   with their tests in `tests/test_ci.py`.
