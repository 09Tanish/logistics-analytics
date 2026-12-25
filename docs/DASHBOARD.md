# Dashboard

One web page with the KPIs of the **synthetic** sample. Its numbers are random
test data and say nothing about the real Olist business; a notice that stays at
the top of the page says so.

**Online: <https://09tanish.github.io/logistics-analytics/>.** Anyone with the link can open it.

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

## How it goes online

GitHub Pages serves the page, and only CI puts it there. After every merge into
`feature/phase-1-foundation`, once **every** CI job has passed:

1. The job `publish` puts the page online that the MySQL 8.4 job built and checked.
   MySQL 8 is the reference, so a page from another database is never published.
2. The job `online` opens the public address in Chrome and compares the page with the
   committed reports. GitHub may show the previous page for up to ten minutes, so
   it waits up to twelve.

If a CI job fails, nothing is published and the last good page stays online. Pull
requests and other branches publish nothing.

| To | On GitHub |
|---|---|
| Allow publishing (once) | **Settings → Pages → Build and deployment → Source: GitHub Actions**. Ignore the workflows that GitHub then suggests |
| Publish again | **Actions → CI → Run workflow**, branch `feature/phase-1-foundation` |
| Take the page offline | **Settings → Pages**, menu beside the address, **Unpublish site**. The next successful run on the base branch publishes it again |
| Keep it offline | **Settings → Pages → Source: Deploy from a branch**, branch **None**, **Save**. The job `publish` then fails until you allow publishing again |

Without the first setting, `publish` fails and nothing goes online. Change the
setting, then publish again.

GitHub logs the IP addresses of visitors. The page itself collects nothing.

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
| `kpis` | The rows of every [KPI view](KPIS.md). `null` means that there is nothing to divide by; the page shows "–" |

Git ignores `site/`, and the repository guard blocks it.

## Which account reads what

| Account | Reads |
|---|---|
| `olist_bi` | Every KPI on the page. It can only see the warehouse |
| `olist_app` | The state of the latest run and its check results. They are in the staging schema, which `olist_bi` cannot see |

The files contain no password, user name or server address.

## The page

`dashboard/` holds the template, the style and the script: plain HTML, CSS and
JavaScript without libraries.

- It loads nothing. Its security policy (CSP) allows its own style and script and
  blocks everything else.
- Data is always inserted as text, never as HTML.
- Numbers have the digits of the KPI views, which round once. Only the amounts
  beside bars and in the tiles at the top leave out the cents; the tables show them.
- Every chart has a table with its numbers. You can read a chart with a mouse, by
  touch or with the keyboard (Tab, arrow keys, Esc).
- It follows the light or dark setting of your device and adapts to small screens.

## How it is checked

- On MySQL 8.0, MySQL 8.4, TiDB 7.5 and TiDB 8.5, CI builds the page after the
  data-quality checks; a failed check ends the job before that. Then
  `python scripts/ci/verify_dashboard.py site` opens the page in Chrome without
  a network. It passes only if the data equals the committed reports, the browser
  reports no error, and every headline number, bar and table cell equals the data.
  The public page has to pass the same check; the script also takes its address.
- The tests plant mistakes. A failed check, data that is not synthetic or checks
  that did not run must stop the build. A page with a wrong number, no notice or
  an altered script must not pass.
