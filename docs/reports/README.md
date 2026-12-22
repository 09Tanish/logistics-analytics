# Example reports (SYNTHETIC data)

> ⚠️ Every report in this folder was produced from the **synthetic** sample in
> `data/sample/`. The numbers describe randomly generated test data. They are
> **not** facts about the real Olist business and must not be used as insights.

| File | Produced by |
|---|---|
| `profiling_report_synthetic.md` / `.json` | `olist-pipeline profile --sample --reports docs/reports` |
| `data_quality_report_synthetic.md` / `.json` | `olist-pipeline run --sample --schema-prefix olist_test --reports docs/reports` |

The reports contain no timestamps, so they are reproducible. The test suite
regenerates them and checks that they match these files byte for byte (the DQ
report check needs MySQL). Reports from the original dataset go to the
git-ignored `reports/` folder and are never committed.
