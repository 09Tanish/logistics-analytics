# Management insights (SYNTHETIC example)

**Dataset:** SYNTHETIC sample data (not real Olist data)

> ⚠️ This report describes the **SYNTHETIC** sample. Its numbers are random and have **no
> business meaning**: they say nothing about Olist, and no decision may rest on them. The
> report shows managers the format, and how facts are kept apart from guesses.

Every figure comes with the size of its group and its source: a view and column of the
[KPI report](kpi_report_synthetic.md), or words quoted from the
[EDA report](eda_report_synthetic.md) or its [insights](eda_insights_synthetic.md) (in a
quoted table row, ": " separates the cells). The [Power BI report](../POWERBI.md) shows
the figures that have a measure.

## Summary

- **Sales:** 400 orders with an item value of R$ 354,118.22, from 2017-01-03 to 2018-08-22.
- **Delivery:** 69.1% of the 349 delivered orders arrived on time. The 108 late ones came
  6.59 days after the promised date on average.
- **Where the time goes:** transit takes 13.92 of the 17.53 days of an average delivery.
- **Customers:** 58 of 340 came back. The average review score is 3.08, with no clear
  difference between late and other orders.
- **Sellers and products:** the top five categories bring 60.2% of the item value. No
  seller is clearly less punctual than the others.

## Verified figures

### Executive

| Figure | Value | Group | Source | Measure |
|---|---:|---|---|---|
| First purchase | 2017-01-03 | 400 orders | `kpi_overview.first_order_date`, `kpi_overview.orders` | First order date |
| Last purchase | 2018-08-22 | 400 orders | `kpi_overview.last_order_date`, `kpi_overview.orders` | Last order date |
| Item value | R$ 354,118.22 | 400 orders | `kpi_overview.item_value`, `kpi_overview.orders` | Item value |
| Average order value | R$ 919.79 | 385 orders with items | `Item value per order (R$): 385: 919.79` | Average order value |
| Freight as a share of item value | 3.9% | 400 orders | `kpi_overview.freight_pct`, `kpi_overview.orders` | Freight % |
| Canceled orders | 8 | 400 orders | `kpi_by_order_status[canceled].orders`, `kpi_overview.orders` | Orders |
| Highest item value of a month: 2017-03 | R$ 28,921.65 | 29 orders | `kpi_by_month[2017-03].item_value`, `kpi_by_month[2017-03].orders` | Item value |

### Logistics

| Figure | Value | Group | Source | Measure |
|---|---:|---|---|---|
| On time | 69.1% | 349 delivered orders | `kpi_overview.on_time_pct`, `kpi_overview.delivered_orders` | On-time % |
| Late orders | 108 | 349 delivered orders | `kpi_overview.late_orders`, `kpi_overview.delivered_orders` | Late orders |
| Average delay | 6.59 days | 108 late orders | `kpi_overview.avg_days_late`, `kpi_overview.late_orders` | Average days late |
| Average delivery time | 17.53 days | 349 delivered orders | `kpi_overview.avg_delivery_days`, `kpi_overview.delivered_orders` | Average delivery days |
| Average approval time | 0.93 days | 349 delivered orders | `kpi_overview.avg_approval_days`, `kpi_overview.delivered_orders` | Average approval days |
| Average handling time | 2.68 days | 349 delivered orders | `kpi_overview.avg_handling_days`, `kpi_overview.delivered_orders` | Average handling days |
| Average transit time | 13.92 days | 349 delivered orders | `kpi_overview.avg_transit_days`, `kpi_overview.delivered_orders` | Average transit days |
| Lowest on-time share of a state: MG | 47.6% | 21 delivered orders | `kpi_by_customer_state[MG].on_time_pct`, `kpi_by_customer_state[MG].delivered_orders` | On-time % (10+ deliveries) |
| Highest on-time share of a state: PE | 75.9% | 29 delivered orders | `kpi_by_customer_state[PE].on_time_pct`, `kpi_by_customer_state[PE].delivered_orders` | On-time % (10+ deliveries) |
| Median transit time of late orders | 19.7 days | 108 late orders | `Median transit: 19.7 days for late orders`, `Late: 108` | none |
| Median transit time of the others | 10.4 days | 241 orders on time | `10.4 days for the others`, `On time: 241` | none |
| Median promise of late orders | 15.0 days | 108 late orders | `The median promise was 15.0 days for late orders`, `Late: 108` | none |
| Median promise of the others | 28.0 days | 241 orders on time | `28.0 days for the others`, `On time: 241` | none |

### Customers

| Figure | Value | Group | Source | Measure |
|---|---:|---|---|---|
| Customers who came back | 58 | 340 customers | `58 of 340 customers came back` | Repeat customers |
| Their share | 17.1% | 340 customers | `17.1% of the customers ordered more than once`, `Customers: 340` | Repeat customer % |
| Highest number of orders of a state: SP | 58 | 400 orders | `kpi_by_customer_state[SP].orders`, `kpi_overview.orders` | Orders |
| Average review score | 3.08 | 397 reviews | `kpi_overview.avg_review_score`, `kpi_overview.reviews` | Average review score |
| Review score, 8+ days late | 3.09 | 45 reviews | `kpi_by_delivery_result[8+ days late].avg_review_score`, `kpi_by_delivery_result[8+ days late].reviews` | Average review score |
| Review score, 8+ days early | 2.99 | 156 reviews | `kpi_by_delivery_result[8+ days early].avg_review_score`, `kpi_by_delivery_result[8+ days early].reviews` | Average review score |

### Sellers and products

| Figure | Value | Group | Source | Measure |
|---|---:|---|---|---|
| Item value of the top five categories | 60.2% | 14 categories | `The top 5 categories bring 60.2% of the item value`, `lead 14 categories` | none |
| Highest item value of a category: telephony | R$ 56,980.58 | 71 items | `kpi_by_category[telephony].item_value`, `kpi_by_category[telephony].items` | Item value |
| Highest freight share of a category: unknown | 5.2% | 9 items | `kpi_by_category[unknown].freight_pct`, `kpi_by_category[unknown].items` | Freight % |
| Highest item value of a seller | R$ 25,874.93 | 27 items | `kpi_by_seller[42deffccf86c2ca2e08596db1d870966].item_value`, `kpi_by_seller[42deffccf86c2ca2e08596db1d870966].items` | Item value |
| Lowest on-time share of a seller | 42.1% | 19 delivered orders | `kpi_by_seller[b386f7a4c991603f28c13091444d610b].on_time_pct`, `kpi_by_seller[b386f7a4c991603f28c13091444d610b].delivered_orders` | On-time % (10+ deliveries) |
| Handling time of the same seller | 2.74 days | 19 delivered orders | `kpi_by_seller[b386f7a4c991603f28c13091444d610b].avg_handling_days`, `kpi_by_seller[b386f7a4c991603f28c13091444d610b].delivered_orders` | Average handling days |
| Credit card, share of the payment value | 70.6% | 290 payments | `kpi_by_payment_type[credit_card].payment_value_pct`, `kpi_by_payment_type[credit_card].payments` | Payment value % |

Only states and sellers with at least ten delivered orders are compared by punctuality.

## Hypotheses to test

These are **not findings**. The figures above fit them, but do not prove them.

### Transport, not the seller, makes orders late

- **Observation:** the median transit time is 19.7 days for late orders and 10.4 days for the others.
- **Possible explanation:** some carriers or routes are slow.
- **How to test it:** ask for the carrier of each order (the data does not name it) and
  compare carriers on the same route.
- **What would disprove it:** all carriers need the same time on the same route, or late
  orders were handed over later than others.

### Some orders are late only because too little time was promised

- **Observation:** the median promise was 15.0 days for late orders and 28.0 days for the others.
- **Possible explanation:** the promised date does not follow the time that a route really takes.
- **How to test it:** compare late and other orders of the same route and month, and find
  out how the promised date is calculated.
- **What would disprove it:** on the same route, orders with a short promise are late as
  rarely as orders with a long one.

### Customers in MG get a worse service

- **Observation:** 47.6% on time in MG, with 21 delivered orders, against 69.1% overall.
- **Possible explanation:** longer routes, or chance: the statistical test in the EDA
  found no clear difference between the states.
- **How to test it:** repeat the comparison with more orders and by seller state.
- **What would disprove it:** the difference disappears with more orders, or between
  orders that come from the same seller state.

### The seller with the lowest on-time share hands over late

- **Observation:** 42.1% of 19 delivered orders were on time.
- **Possible explanation:** slow handling at this seller.
- **How to test it:** compare the handling time with that of all orders. Here it is
  2.74 days against 2.68 days, which speaks against it.
- **What would disprove it:** with more orders, the handling time stays the usual one.

### Low review scores have another reason than late delivery

- **Observation:** orders that were very late score 3.09, very early ones 2.99.
- **Possible explanation:** the product or the seller decides the score.
- **How to test it:** compare scores by category and seller, for orders on time only.
- **What would disprove it:** with more reviews, late orders score clearly lower within
  the same category and seller.

## Limits

- The numbers are random. A pattern in them is chance or a rule of the generator.
- Item value is not revenue: it includes canceled orders and leaves out freight. Costs,
  profit, carriers and marketing are not in the data.
- Punctuality covers delivered orders only. Dates are dates of purchase.
- Groups are small. The lowest and the highest of many groups always look special.
- The figures describe the whole sample. With a filter, the Power BI report shows others.

## Make this report from the original data

You do this on your own computer:

1. Run `olist-pipeline run`, then refresh the report ([steps](../../powerbi/README.md#refresh)).
   The label must say "Original Olist data". Run `olist-eda` for the medians, the tests and
   the share of the top categories.
2. Copy this file to `reports/management_insights_original.md`. Git ignores that folder.
   Delete all figures and conclusions, and replace the dataset line and the warning by the
   source, the licence (CC BY-NC-SA 4.0) and the date of the refresh.
3. Reset all filters. Take each figure from its page, with its group size, measure and
   any filter you set. Name the lowest or highest only among groups that are large enough.
4. Write a hypothesis for each figure you want to explain, with a test and what would
   disprove it. Write the summary last, from verified figures only.
5. **Never commit it**, nor its pictures or exports, and do not copy it into `docs/`.
