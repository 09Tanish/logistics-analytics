# Power BI report

An interactive report for managers on top of the MySQL warehouse: sales, delivery,
customers, sellers and products. It is a Power BI project (`powerbi/olist.pbip`): text
files without data. Each user loads the data from their own MySQL.

> **No number about the real business is in this repository.** The checks use the
> synthetic sample, whose values are random. Numbers from the original data exist only on
> the computer of the person who loads it.

| You want to | Read |
|---|---|
| Install, connect, refresh, fix errors | [powerbi/README.md](../powerbi/README.md) |
| Look up a number | [powerbi/measures.md](../powerbi/measures.md), [KPIS.md](KPIS.md) |
| Understand or extend the model | [POWERBI_MODEL.md](POWERBI_MODEL.md) |
| See how to write up the results | [Management insights, SYNTHETIC example](reports/management_insights_synthetic.md) |

## The areas

| Area | Questions |
|---|---|
| Executive | How much do we sell, and is it growing? Do orders arrive on time? Are customers satisfied? |
| Logistics | Where and when are deliveries late? Which stage takes the time: approval, handling or transit? Do we promise the right date? |
| Customers | How many people buy, and how many come back? Where do they live? How do they rate their orders? |
| Sellers and products | Which sellers and categories bring the value? Who delivers late? What does freight cost? How do customers pay? |

A further page, **About the data**, has the definitions and the size of the selection.

## Find your way

- **Change the page** with the buttons at the top. In Power BI Desktop, hold Ctrl while
  you click them, or use the page tabs at the bottom.
- **Look at the label** below the title first. It says whether you see the SYNTHETIC sample
  or the original data.
- **Purchase date and customer state** apply to all pages. The third filter in the header
  applies to its own page only.
- **Click a bar, point or row** to filter the rest of the page by it. Ctrl and click
  selects several.
- **Reset:** click the same bar or row again. Clear a filter in the header with the eraser
  that appears when you point at it. Check the header before you quote a number, because
  its choices stay when you change the page.

## Read the numbers

- **Dates are dates of purchase.** "Late orders in March" were bought in March, whenever
  they arrived. The latest months can hold orders that are still under way, and look
  better than they will be.
- **Item value is not revenue.** It adds up the item prices, without freight, and includes
  canceled orders. Costs and profit are not in the data.
- **On-time % covers delivered orders only.** An order that never arrived is not late in
  this number. Arrival on the promised day is on time.
- **Small groups say little.** One late order of two is 50%. Rankings by punctuality show only
  states and sellers with at least 10 delivered orders. That is still few: look at the
  group size.
- **Rows can add up to more than the total.** An order with two sellers counts once for
  each of them, but once in the total. The same holds for categories and payment types.
- **Blank is not zero.** Blank means that there is nothing to count or to divide by.
- **A difference is not a cause.** The report shows what happened, not why.

## How the numbers are checked

SQL defines the KPIs; the measures repeat them so that they can follow every filter.
So the two are compared, on the synthetic sample only:

| Check | What it does |
|---|---|
| `tests/test_powerbi.py`, in the ordinary CI | Checks the project files without Power BI |
| `.github/workflows/powerbi.yml` | Opens the project in the real Power BI Desktop. Compares every measure with an independent recalculation, for many filters, and with the SQL KPI views where they have the same KPI. Clicks through filters, page buttons and a bar like a user and checks the cards. Takes a picture of each page |

The workflow runs on a free Windows computer of GitHub. It installs Power BI Desktop there
under Microsoft's licence terms, and needs no Microsoft account. There is no MySQL on
that computer: the one query that reads MySQL is replaced by the rows of the sample.
All other queries, the model, the measures and the pages are those of the project.

### Not checked

- the MySQL connector: installation, sign-in with a password, refresh from a database;
- your computer, with its version and language of Power BI Desktop;
- the original data. The speed was tried once with the sample copied to 100,000 orders,
  about the size of the original: every query was answered, and the slowest one, all
  measures for each of 3,000 sellers, took 19 seconds. The pages ask for much less.

After the first refresh with your data, compare the executive page without filters with
`SELECT * FROM kpi_overview` in the same warehouse. Percentages there are rounded to one
decimal and averages to two.

## Why a text project and not a .pbix file

- **A `.pbix` file holds the imported data.** Original data must never be in Git
  ([DATASET.md](DATASET.md)). Text files hold only the definitions.
- **Changes can be reviewed.** Git shows which measure or visual changed.
- **Tests can read it**, and the repository guard can look for data and passwords.

A `.pbit` template has no data either, but it is one binary file, so neither works for it.
Never commit a `.pbix` file or a `.pbi/` folder:
[What never to commit](../powerbi/README.md#what-never-to-commit).
