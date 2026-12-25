# Dashboard

One web page with the KPIs of the **synthetic** sample. Its numbers are random
test data and say nothing about the real Olist business; a notice that stays at
the top of the page says so.

The page is **not online**; [public hosting is deferred](#public-hosting-is-deferred).
You can open the page that CI built, or build it yourself.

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
  The script also takes the address of a page that is online.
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
