# KPI views

`olist-pipeline warehouse` ends by creating ten KPI views in the warehouse
schema (`sql/warehouse/04_kpi_views.sql`). The [dashboard](DASHBOARD.md) and
reports read these views, so that every KPI has one definition. The
[Power BI report](POWERBI.md) repeats them as measures, which are compared with the views.

[`reports/kpi_report_synthetic.md`](reports/kpi_report_synthetic.md) shows all of
them for the **synthetic** sample. Those numbers are random test data and say
nothing about the real Olist business.

## Views

| View | One row per | Question |
|---|---|---|
| `kpi_overview` | whole dataset (always one row) | How are orders and deliveries doing overall? |
| `kpi_by_month` | month of purchase | Is delivery getting better or worse? |
| `kpi_by_customer_state` | customer state | Where do customers wait longest? |
| `kpi_delivery_stages_by_month` | month of purchase | Which stage takes the time: approval, handling or transport? |
| `kpi_by_route` | seller state and customer state | Which routes are slow or expensive? |
| `kpi_by_seller` | seller | Which sellers hand over late? |
| `kpi_by_category` | product category | What does it cost to ship each kind of product? |
| `kpi_by_delivery_result` | delivery result, from early to late | Do late orders get worse reviews? |
| `kpi_by_payment_type` | payment type | How do customers pay? |
| `kpi_by_order_status` | order status | How many orders are canceled or still under way? |

`order_measures` is a helper view with one row per order. It holds the
definitions that several KPI views share.

`detail_orders`, `detail_items` and `detail_payments` list the rows behind the KPIs, one
per order, item or payment. `is_delivered = 1` marks the orders that `delivered_orders`
counts, and `is_late = 1` those that `late_orders` counts.

## Columns

A column has the same definition in every view. It covers the orders, items or
payments that belong to the row.

| Column | Definition |
|---|---|
| `orders` | Number of orders. By route, seller, category and payment type: orders with at least one such item or payment. |
| `delivered_orders` | Orders with the status `delivered` and a delivery date |
| `late_orders` | Delivered orders that arrived after the estimated date. Arriving on that date is on time. |
| `on_time_pct` | Delivered orders that were not late, as a percentage of `delivered_orders` |
| `avg_delivery_days` | Average days from purchase to delivery |
| `avg_days_late` | Average days after the estimated date, for late orders only |
| `avg_approval_days` | Average days from purchase to payment approval |
| `avg_handling_days` | Average days from approval to handover to the carrier |
| `avg_transit_days` | Average days from handover to delivery |
| `measured_orders` | Delivered orders with all four timestamps. The three averages above cover exactly these orders. |
| `items` | Number of items |
| `item_value` | Sum of the item prices in Brazilian reais, without freight |
| `freight_value` | Sum of the freight charged, in Brazilian reais |
| `freight_pct` | `freight_value` as a percentage of `item_value` |
| `avg_item_weight_g` | Average product weight of the items in grams. Items of unknown weight are left out. |
| `reviews` | Number of reviews. An order can have several. |
| `avg_review_score` | Average review score, from 1 (worst) to 5 (best) |
| `payments` | Number of payment records. An order can have several. |
| `payment_value` | Sum of the payments in Brazilian reais |
| `payment_value_pct` | `payment_value` as a percentage of all payments |
| `avg_installments` | Average number of installments per payment record |
| `orders_pct` | `orders` as a percentage of all orders |
| `first_order_date`, `last_order_date` | Dates of the first and the last purchase |
| `calendar_month` | Month of purchase, `yyyy-mm` |
| `customer_state`, `seller_state` | Two-letter state, or `unknown` |
| `seller_id` | Anonymous seller ID from the source |
| `category` | Product category in English, or `unknown` |
| `delivery_result`, `sort_order` | Delivery compared with the estimated date, and its position in the list |
| `payment_type`, `order_status` | As in the source |

## Reading the numbers

- **Never average a percentage or an average.** For a quarter, add up
  `delivered_orders` and `late_orders` of its months and divide again. Each view
  divides totals and rounds once, half up: percentages to one decimal,
  averages to two and weights to whole grams.
- **NULL means that there is nothing to divide by**, for example in a month
  without deliveries.
- **What adds up.** Months, customer states, delivery results and order statuses
  contain every order once, so their `orders` add up to the overview. An order
  with two sellers counts for both, so the `orders` of sellers, routes,
  categories and payment types add up to more. Item value and freight always
  add up. Rounded percentages can add up to 100.1 or 99.9.
- **Recent months look faster than they are.** Orders under way are missing from
  the delivery averages, and slow orders are under way for longest.
- **Handling time can be negative**, if an order was handed over before its
  approval was recorded. Such orders stay in, so the stages of an order always
  add up to its delivery time.
- **Handling time and lateness belong to the whole order.** If an order has two
  sellers, both get the same values, whoever caused the delay.
- **Views have no fixed order.** Use `ORDER BY`:

  ```sql
  SELECT * FROM olist_warehouse.kpi_by_month ORDER BY calendar_month;
  ```

While the warehouse is being rebuilt, and after a rebuild that failed, the views
do not exist. A dashboard then gets an error, never half-loaded numbers.

Read the views with the read-only account `olist_bi`, not with the pipeline
account: see [Database permissions](DATA_ENGINEERING.md#database-permissions).

## How the KPIs are checked

- `tests/integration/test_kpi_views_mysql.py` compares every view, for all months and
  for every range of months, with a recalculation in plain Python
  (`tests/kpi_model.py`), also for cases that the
  sample lacks: missing states, free items, a month without deliveries.
- CI compares the views with the committed report on MySQL 8.0, MySQL 8.4,
  TiDB 7.5 and TiDB 8.5. Every value must be identical on all four.

To change a KPI, edit `sql/warehouse/04_kpi_views.sql`, the recalculation in
`tests/kpi_model.py` and this page. Then load the sample and update the report:

```text
olist-pipeline run --sample --schema-prefix olist_test
python scripts/ci/verify_kpis.py --write
```

A new column also needs a heading in `dashboard/format.js`. A new view needs an entry
in `KPI_VIEWS` (`warehouse.py`) and a table on the [dashboard](DASHBOARD.md). CI
fails until the page shows them.
