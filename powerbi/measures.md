# Measure library

The report uses the measures below. They live in the table `KPIs`
(`olist.SemanticModel/definition/tables/KPIs.tmdl`).
[docs/KPIS.md](../docs/KPIS.md) defines every measure that has a column in the SQL
views. "new" marks a measure that the views do not have.

## Orders

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Orders | Number of orders; with a seller, category or payment type, orders with at least one such item or payment. | `orders` | `#,0` |
| Orders % | Orders as a share of the orders of all statuses within the other filters. | `orders_pct` | `0.0%` |
| Orders with items | Number of orders with at least one item in the selection. | new | `#,0` |
| First order date | Date of the first purchase in the selection. | `first_order_date` | `yyyy-mm-dd` |
| Last order date | Date of the last purchase in the selection. | `last_order_date` | `yyyy-mm-dd` |
| Orders per day | Average number of orders per calendar day from the first to the last order date in the selection. | new | `#,0.00` |

## Sales

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Item value | Sum of the item prices in Brazilian reais, without freight and including canceled orders. | `item_value` | `#,0` |
| Freight | Sum of the freight charged, in Brazilian reais. | `freight_value` | `#,0` |
| Freight % | Freight as a share of the item value. | `freight_pct` | `0.0%` |
| Items | Number of items. | `items` | `#,0` |
| Average order value | Item value per order with items, in Brazilian reais and without freight. | new (as in `docs/EDA.md`) | `#,0.00` |
| Average item price | Item value per item, in Brazilian reais. | new | `#,0.00` |
| Average item weight | Average product weight of the items in grams, leaving out items of unknown weight. | `avg_item_weight_g` | `#,0` |

## Trend

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Item value previous year | Item value of the same dates one year earlier, up to the last order date and only if the data covers that whole earlier period. | new | `#,0` |
| Item value vs previous year % | Change of the item value against the same dates one year earlier. | new | `+0.0%;-0.0%;0.0%` |
| Orders previous year | Orders of the same dates one year earlier, up to the last order date and only if the data covers that whole earlier period. | new | `#,0` |
| Orders vs previous year % | Change of the number of orders against the same dates one year earlier. | new | `+0.0%;-0.0%;0.0%` |

## Delivery

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Delivered orders | Orders with the status delivered and a delivery date. | `delivered_orders` | `#,0` |
| Late orders | Delivered orders that arrived after the estimated date. | `late_orders` | `#,0` |
| On-time % | Delivered orders that were not late, as a share of the delivered orders. | `on_time_pct` | `0.0%` |
| Late % | Late orders as a share of the delivered orders. | new (100 minus `on_time_pct`) | `0.0%` |
| Average delivery days | Average days from purchase to delivery. | `avg_delivery_days` | `#,0.00` |
| Average days late | Average days after the estimated date, for late orders only. | `avg_days_late` | `#,0.00` |
| Average approval days | Average days from purchase to payment approval, for measured orders. | `avg_approval_days` | `#,0.00` |
| Average handling days | Average days from approval to handover to the carrier, for measured orders. | `avg_handling_days` | `#,0.00` |
| Average transit days | Average days from handover to delivery, for measured orders. | `avg_transit_days` | `#,0.00` |
| Measured orders | Delivered orders with all four timestamps, which the three stage averages cover. | `measured_orders` | `#,0` |
| Average promised days | Average days from the purchase date to the estimated date, for delivered orders only. | new | `#,0.00` |
| Average days vs promise | Average days from the estimated date to the delivery date, for delivered orders only, below zero if they arrive early. | new | `#,0.00` |
| On-time % (10+ deliveries) | On-time share, shown only from 10 delivered orders, for ranking states and sellers. | new | `0.0%` |

## Reviews

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Reviews | Number of reviews; an order can have several. | `reviews` | `#,0` |
| Average review score | Average review score, from 1 (worst) to 5 (best). | `avg_review_score` | `#,0.00` |

## Customers

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Customers | Number of different people with an order in the selection. | new | `#,0` |
| Repeat customers | Number of people with two or more orders in the selection. | new | `#,0` |
| Repeat customer % | Repeat customers as a share of the customers. | new | `0.0%` |
| Orders per customer | Average number of orders per customer in the selection. | new | `#,0.00` |
| Item value per customer | Item value per customer in the selection, in Brazilian reais; not a lifetime value. | new | `#,0.00` |
| First orders | Orders that were the first of their customer in the whole data. | new | `#,0` |
| Repeat orders | Orders of customers who had already ordered before in the data. | new | `#,0` |
| Repeat order % | Repeat orders as a share of the orders. | new | `0.0%` |

## Payments

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Payments | Number of payment records; an order can have several. | `payments` | `#,0` |
| Payment value | Sum of the payments in Brazilian reais. | `payment_value` | `#,0` |
| Payment value % | Payment value as a share of all payment types within the other filters. | `payment_value_pct` | `0.0%` |
| Average installments | Average number of installments per payment record. | `avg_installments` | `#,0.00` |

## Sellers

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Sellers | Number of different sellers with an item in the selection. | new | `#,0` |

## About

| Measure | Meaning | SQL column | Format |
|---|---|---|---|
| Dataset label | Says whether the report shows the synthetic sample or the original data. | new | text |

## How filters reach the measures

In the model, `Orders` filters its items, payments and reviews, and not the other way
round. A measure switches the other way on for itself, so that every measure answers to
every filter:

```dax
Orders =
CALCULATE(
    COUNTROWS(Orders),
    CROSSFILTER(Items[Order key], Orders[Order key], BOTH),
    CROSSFILTER(Payments[Order key], Orders[Order key], BOTH),
    CROSSFILTER(Reviews[Order key], Orders[Order key], BOTH)
)
```

- **An order counts once in each row of a table**, however many matching items it has.
- **Do not add up the orders of sellers, categories, routes or payment types.** An order
  with two sellers counts for both, so their sum is more than the total. The total in
  Power BI counts every order once. The same holds for customers and all delivery measures.
- **Item value, freight, items, payments and reviews add up** within their own table.
  With a filter from another table they cover whole orders: with a payment type, all items
  of the orders that used it; with a seller, all payments and reviews of the orders with
  an item of that seller.
- **Delivery times and lateness belong to the whole order**, so all its sellers share them.
- **Orders without items** count as long as nothing filters items, sellers or products.
- **`Orders %` and `Payment value %`** ignore only the filter on order status or on payment
  type. All other filters apply to both parts of the division.
- **Repeat customers and repeat orders are different.** Repeat customers have two or more
  orders in the selection. A repeat order has an earlier order of the same person anywhere
  in the data, also outside the selection.

## Previous year

The measures compare the selected dates with the same dates one year earlier. Dates after
the last order in the data are left out first, so a month that the data covers partly is
compared with the same part of the earlier month. The first and last order date are those
of the whole data, whatever is filtered.

The result is BLANK if the earlier period starts before the first order in the data. So it
is BLANK without a date filter, and for the first year. 29 February is compared with
28 February. No date is compared with 29 February itself.

An earlier period inside the data can still hold very few orders. The change in % is then
large and says little.

## BLANK

- No rows give BLANK, not 0, so empty categories disappear from a visual. The SQL views
  show 0 in some of these cases, for example `late_orders` in a month without late orders,
  or `item_value` of a status whose orders have no items. Treat both as equal.
- A division gives BLANK if there is nothing to divide by, like NULL in SQL.
- A share is 0% if there is something to divide by but nothing to count. For `Late %`,
  `Repeat customer %` and `Repeat order %`, that needs `+ 0`:

```dax
Late % = DIVIDE([Late orders] + 0, [Delivered orders])
```

## Rounding

The measures are not rounded; only the format shortens them. Totals of money are shown
in whole reais, averages with cents. The views round once, half
up: percentages to one decimal, averages to two, weights to whole grams. Percentages are
fractions here and 0 to 100 in SQL, so multiply by 100 first. Compare after rounding. A value
exactly between two steps can round differently, because Power BI divides in binary numbers.

Money and delivery days have the exact type fixed decimal. Divided by a whole number, that
type keeps only four decimals, and rounding again could then give another result.
So an average converts its total first:

```dax
DIVIDE(CONVERT(SUM(Orders[Delivery days]), DOUBLE), COUNT(Orders[Delivery days]))
```

## Adding a measure

1. If it is a KPI of the SQL views, take the definition from [docs/KPIS.md](../docs/KPIS.md).
   Do not define it a second time.
2. Build it from existing measures if you can: they already handle the filters. If it reads
   a table directly, add `CROSSFILTER` for each of `Items`, `Payments` and `Reviews` that
   it does not read itself.
3. Use `DIVIDE` for every ratio, on totals. Never average an average or a percentage.
4. Add a description (`///`), a `formatString` and a `displayFolder`, and a line on this page.
5. Compare it with SQL for every group and with several filters.
