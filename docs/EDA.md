# Exploratory data analysis

`olist-eda` explores the warehouse with Python and writes a report, business insights and
charts. It reads with the read-only account and changes nothing in the database.

> **No finding about the real business is in this repository.** The committed example
> describes the synthetic sample, whose values are random. Real findings come only from a
> run on the original data, on your computer, and stay there.

## Run it

Load the data first with `olist-pipeline run` (see [DATA_ENGINEERING.md](DATA_ENGINEERING.md)).
`.env` needs the password of the read-only account, `OLIST_DB_BI_PASSWORD`.

| Command | Data |
|---|---|
| `olist-eda` | The original data, on your computer |
| `olist-eda --schema-prefix olist_test` | The synthetic sample |

| Option | Meaning |
|---|---|
| `--output DIR` | Output folder. Default: `OLIST_REPORTS_DIR`, normally `reports/`, which Git ignores |
| `--min-deliveries N` | Compare only states and sellers with this many deliveries. Default: 10 |

Exit codes: `0` done, `1` the analysis could not run, `2` wrong configuration.

| Output | Content |
|---|---|
| `eda_report_<data>.md` | Tables, charts, statistics and the comparison with the KPI views |
| `eda_insights_<data>.md` | Findings with impact, action and limits; hypotheses |
| `eda_charts_<data>/` | 22 charts as PNG |
| `eda_interactive_<data>.html` | Five charts that show values when you point at them. Works without internet |

`<data>` is `synthetic` or `original`. It comes from the audit log of the load, not from the
name of the schema. The same label is in every file and on every chart.

Example with synthetic data: [report](reports/eda_report_synthetic.md),
[insights](reports/eda_insights_synthetic.md).

## When it refuses to run

- The latest pipeline run did not finish, or one of its data-quality checks is missing or failed.
- The rows that Python loaded do not add up to the KPI views.
- Another pipeline run finished while it was reading.

Then no file is written.

## Where the numbers come from

- **KPIs come from the SQL views.** [KPIS.md](KPIS.md) defines them. Delivered, late and the
  delivery times come from the view `order_measures`.
- **Python recalculates each KPI only to compare.** Every value of all ten views must agree.
- **Python adds what the views do not have:** distributions, medians, intervals, tests,
  trends, outliers, correlations, repeat purchases and segments.

## Definitions

| Term | Meaning |
|---|---|
| Revenue, item value | Prices of the items without freight, including canceled orders, as in the KPI views |
| Order value | Item value of an order. Orders without items are left out |
| Customer | A person (`customer_unique_id`), not an order's `customer_id` |
| High spending | The top quarter of the customers by item value |
| Full month | Months at the start or end of the data with less than 25% of the median orders are shown, but not used for trends |
| Distance | Straight line between the postcode areas of seller and customer |
| Less punctual seller | More late orders than chance explains, compared with all rated sellers |

## Statistics

| Question | Method |
|---|---|
| Do two groups differ? | Mann-Whitney test, with Cliff's delta as the size of the effect |
| Do two measures move together? | Spearman's rank correlation |
| Do shares differ between groups? | Chi-squared test, with Cramér's V |
| How certain is a share? | 95% Wilson interval |
| Is a seller different? | Exact binomial test |
| Is there a trend? | Kendall's tau, with the Theil-Sen slope |
| What is an outlier? | Tukey's rule (1.5 interquartile ranges), on logarithms if positive values are strongly skewed. Outliers are counted and kept |

Ranks are used because money and days are skewed. An effect counts as **supported** only if

1. its p-value is below 0.05 after Holm's correction for all tests of the report, and
2. it is large enough to matter: Cliff's delta 0.147, Spearman's rho 0.1 or Cramér's V 0.1.

With 100,000 orders almost every difference has a small p-value, so the second rule matters.

## Reading the insights

| Status | Meaning |
|---|---|
| Verified | Counted in the complete data, or a supported effect |
| No effect found | Nothing found, or too small to matter. This is no proof that there is none |
| Too little data | Not tested |
| Hypothesis | A possible reason that this data cannot prove, with a way to check it |

- **A link is not a cause.** Late orders can also differ in products, sellers and distance.
- **Some links are arithmetic.** A longer transit makes an order late by definition.
- **Orders of the same customer count as independent** in the tests.
- **Seasons cannot be told from a trend** with less than two full years.
- Missing values are left out of each calculation and never filled.

## Code

`src/olist_analytics/eda/`:

| File | Content |
|---|---|
| `run_eda.py` | The command |
| `data_loader.py` | Reads the warehouse, sets types |
| `data_quality.py` | Size, types, missing values, duplicates, relations |
| `order_analysis.py`, `delivery_analysis.py`, `customer_analysis.py`, `seller_analysis.py`, `product_analysis.py` | One topic each; the last one includes payments |
| `statistical_analysis.py` | Descriptions, intervals, outliers, tests, trends |
| `reconciliation.py` | Comparison with the KPI views |
| `insights_generator.py` | Insights and hypotheses |
| `visualizations.py` | Charts |
| `report.py`, `text.py` | Markdown |

## Checks

- `tests/test_eda.py` runs the analysis on the sample without a database. The sample is
  random, so the analysis must not claim an effect there; effects that a test plants must
  be found, with the right direction.
- `tests/integration/test_eda_mysql.py` compares the loaded rows with the CSV files, and
  checks that the database does not change.
- CI runs `olist-eda` on MySQL 8.0, MySQL 8.4, TiDB 7.5 and TiDB 8.5. Both Markdown files must
  equal the committed ones on all four. Only the memory of the tables may differ, because
  it depends on the version of Python.
- The repository guard blocks reports and charts that are not labelled synthetic. It
  recognises a chart by the mark in the file, so **never commit a screenshot of a chart of
  original data**.

After a deliberate change, update the committed example:

```text
olist-pipeline run --sample --schema-prefix olist_test
olist-eda --schema-prefix olist_test --output reports/eda_sample
python scripts/ci/verify_eda.py reports/eda_sample --write
```
