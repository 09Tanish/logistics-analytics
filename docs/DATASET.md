# Dataset: attribution, licence and handling

## Source

**Brazilian E-Commerce Public Dataset by Olist**
Published by Olist on Kaggle:
<https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce>

The dataset holds about 100,000 anonymised orders placed between 2016 and 2018
on the Olist Store, a Brazilian marketplace. It covers order status, prices,
payments, freight, customer location, product attributes and customer reviews.
Olist anonymised the data: company and partner names in review text were
replaced with names of Game of Thrones houses.

## Licence

As published on Kaggle, the dataset is licensed under
**Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International
(CC BY-NC-SA 4.0)**: <https://creativecommons.org/licenses/by-nc-sa/4.0/>.

> Check the current licence on the Kaggle page before any reuse. The text
> above is a summary, not legal advice.

What this means for this project:

- **Attribution:** credit Olist and link the Kaggle page in any report,
  dashboard or publication that uses the data. This file and the README do
  that.
- **Non-commercial:** the data and anything derived from it may only be used
  for non-commercial purposes, such as this portfolio/learning project.
- **ShareAlike:** if you redistribute derived data (exported tables, `.pbix`
  files with embedded data), it must carry the same licence.

The project **source code** is licensed separately under the MIT License
(see [`LICENSE`](../LICENSE)). That licence covers only code and documentation
written for this project. It does not cover the Olist dataset, which this
project does not own.

## Handling rules in this repository

1. **The original CSV files are never committed.** They stay on the local
   machine in `data/raw/` (git-ignored) or in any folder set with
   `OLIST_RAW_DATA_DIR`. `.gitignore` blocks the original file names
   everywhere except the synthetic sample folder, and also blocks `*.zip`.
   The pipeline refuses to load them into a database on another computer.
2. **Power BI `.pbix` files are not committed.** In Import mode they embed
   the full dataset. The report is a Power BI project instead: text files
   without data (see [`POWERBI.md`](POWERBI.md)).
3. **The synthetic sample** in `data/sample/` is randomly generated, labelled
   as synthetic and never used to report insights (see
   [`data/sample/README.md`](../data/sample/README.md)).
4. **Insights** in reports and dashboards come only from runs against the
   original data on the local machine.

## The nine source files

| File | Grain | Key | Rows (original) |
|---|---|---|---:|
| `olist_orders_dataset.csv` | order | `order_id` | 99,441 |
| `olist_customers_dataset.csv` | customer per order | `customer_id` | 99,441 |
| `olist_order_items_dataset.csv` | item within order | `order_id, order_item_id` | 112,650 |
| `olist_order_payments_dataset.csv` | payment within order | `order_id, payment_sequential` | 103,886 |
| `olist_order_reviews_dataset.csv` | review | `review_id, order_id` | 99,224 |
| `olist_products_dataset.csv` | product | `product_id` | 32,951 |
| `olist_sellers_dataset.csv` | seller | `seller_id` | 3,095 |
| `olist_geolocation_dataset.csv` | zip-prefix sample | *(none)* | 1,000,163 |
| `product_category_name_translation.csv` | category | `product_category_name` | 71 |

The row counts exclude the header and count records, not physical lines,
because review comments contain line breaks. They come from a one-off
format check of the original files and will be used to validate a complete
load.

## Format facts the pipeline must handle

These were confirmed against the original files:

- Encoding is UTF-8. `product_category_name_translation.csv` starts with a
  **BOM**, so the files are read with `utf-8-sig`.
- Line endings are mixed: **CRLF** in the reviews and translation files, LF
  elsewhere.
- Quoting is **inconsistent**: IDs and zip prefixes are sometimes quoted,
  sometimes not.
- Zip prefixes are 5-digit strings with **leading zeros** (`01037`). They
  must be read as text, not as numbers.
- Review comments contain **line breaks inside quoted fields** (3,852
  fields).
- Column names keep source typos: `product_name_lenght`,
  `product_description_lenght`.
- `review_id` is **not unique** (814 duplicates). The unique key is
  `(review_id, order_id)`. An order can have more than one review.
- Timestamps use `YYYY-MM-DD HH:MM:SS` with no time zone (local Brazil time).
- Blank values mean NULL: order lifecycle timestamps, product categories
  and attributes, and review comments.

The machine-readable version of this contract is
[`src/olist_analytics/schemas.py`](../src/olist_analytics/schemas.py).
