# ⚠️ SYNTHETIC SAMPLE DATA: NOT REAL OLIST DATA

Every file in this folder is **synthetic**. The files are generated randomly by
`olist_analytics.synthetic` (seed `42`) for **development and automated testing
only**.

- They are **not** derived from, sampled from or anonymised from the real Olist
  dataset.
- All values are drawn independently at random. **No real business patterns are
  modelled**: there is no link between delivery delay and review score,
  seasonality, regional effects and so on.
- **Never** use these files to report figures, trends or business insights.
  Every insight in this project must come from the original dataset, run
  locally.

## Why they exist

The original dataset is not stored in Git (see [`docs/DATASET.md`](../../docs/DATASET.md)).
These files let the pipeline, the SQL scripts and the tests run anywhere,
including in cloud CI. They use the **exact same file names, headers and byte
format** as the originals, including these quirks:

| Quirk | Where |
|---|---|
| UTF-8 BOM, CRLF line endings, unquoted header | `product_category_name_translation.csv` |
| CRLF line endings, multi-line quoted comments, accented text | `olist_order_reviews_dataset.csv` |
| Inconsistent quoting of IDs and zip prefixes | all files |
| Zip prefixes with leading zeros (`01234`) | customers, sellers, geolocation |
| Blank (NULL) timestamps / categories / dimensions | orders, products |
| Source column typos (`product_name_lenght`) | products |
| Duplicate rows, several rows per zip prefix | geolocation |
| Zip prefixes missing from geolocation | customers, sellers |
| Category without English translation (`pc_gamer`) | products |
| Duplicate `review_id`, orders with two reviews | reviews |
| Repeat customers, multi-item orders, split payments | customers, items, payments |

## Row counts

| File | Rows |
|---|---:|
| `olist_customers_dataset.csv` | 400 |
| `olist_geolocation_dataset.csv` | 86 |
| `olist_order_items_dataset.csv` | 467 |
| `olist_order_payments_dataset.csv` | 427 |
| `olist_order_reviews_dataset.csv` | 397 |
| `olist_orders_dataset.csv` | 400 |
| `olist_products_dataset.csv` | 80 |
| `olist_sellers_dataset.csv` | 25 |
| `product_category_name_translation.csv` | 12 |

`SYNTHETIC_DATA_MANIFEST.json` records the seed, the generator version and a
SHA-256 hash of every file.

## Regenerating

```bash
olist-generate-sample --output data/sample --seed 42
```

The output is byte-for-byte reproducible. The test suite fails if the
committed files differ from the generator's output, so never edit these files
by hand: change the generator and regenerate instead.
