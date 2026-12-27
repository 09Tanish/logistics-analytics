# data/

| Folder | Contents | In Git? |
|---|---|---|
| `raw/` | The **original** Olist CSVs (copy them here, or point `OLIST_RAW_DATA_DIR` elsewhere) | ❌ git-ignored |
| `processed/` | Intermediate cleaned files produced by the pipeline | ❌ git-ignored |
| `exports/` | Your own CSV exports of warehouse views. Power BI does not need them: it reads MySQL | ❌ git-ignored |
| `sample/` | **Synthetic** test data in the original format | ✅ committed |

Never commit the original dataset. See [`../docs/DATASET.md`](../docs/DATASET.md).
