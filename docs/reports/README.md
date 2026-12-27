# Example reports (SYNTHETIC data)

> ⚠️ Every report in this folder was produced from the **synthetic** sample in
> `data/sample/`. The numbers describe randomly generated test data. They are
> **not** facts about the real Olist business and must not be used as insights.

| File | Produced by |
|---|---|
| `profiling_report_synthetic.md` / `.json` | `olist-pipeline profile --sample --reports docs/reports` |
| `data_quality_report_synthetic.md` / `.json` | `olist-pipeline run --sample --schema-prefix olist_test --reports docs/reports` |
| `kpi_report_synthetic.md` | the same run, then `python scripts/ci/verify_kpis.py --write` |
| `eda_report_synthetic.md`, `eda_insights_synthetic.md`, `eda_charts_synthetic/` | `olist-eda --schema-prefix olist_test`, then `python scripts/ci/verify_eda.py DIR --write` |
| `management_insights_synthetic.md` | written by hand; every figure comes from the KPI and EDA reports |

The reports contain no timestamps, so they are reproducible. The test suite
regenerates the generated ones and checks that they match these files byte for byte (the DQ,
KPI and EDA report checks need MySQL; charts may differ in a few pixels, and the
memory of the tables with the version of Python). `tests/test_docs.py` looks up every
figure of the management insights in the other reports. Reports from the original dataset
go to the git-ignored `reports/` folder and are never committed.
