# EDA report

**Dataset:** SYNTHETIC sample data (not real Olist data)

> ⚠️ This report was produced from the **synthetic** sample. Its numbers are random and say nothing about the real Olist business. It shows what the analysis does. Do not act on it.

Method and definitions: `docs/EDA.md`. KPI definitions: `docs/KPIS.md`. Findings and actions are in the insights file next to this report.

## 1. Key figures

| Figure | Value |
|---|---:|
| Orders | 400 |
| Purchases | 2017-01-03 to 2018-08-22 |
| Customers | 340 |
| Sellers | 25 |
| Item value | R$ 354,118.22 |
| Freight | R$ 13,742.51 (3.9%) |
| Average order value (items, without freight) | R$ 919.79 |
| Median order value | R$ 922.30 |
| Delivered orders | 349 |
| On time | 69.1% |
| Average delivery time | 17.53 days |
| Average delay of late orders | 6.59 days |
| Average review score | 3.08 |

## 2. Dataset overview

The warehouse holds purchases from 2017-01-03 to 2018-08-22: 597 days, of which 305 have no order.

### Tables

| Table | Rows | Columns | Memory (MB) | Repeated rows |
|---|---:|---:|---:|---:|
| `dim_date` | 633 | 12 | 0.19 | 0 |
| `dim_customer` | 400 | 8 | 0.16 | 0 |
| `dim_seller` | 25 | 7 | 0.01 | 0 |
| `dim_product` | 80 | 12 | 0.02 | 0 |
| `fact_orders` | 400 | 26 | 0.15 | 0 |
| `fact_order_items` | 467 | 10 | 0.08 | 0 |
| `fact_payments` | 427 | 8 | 0.09 | 0 |
| `fact_reviews` | 397 | 10 | 0.10 | 0 |

A repeated row equals an earlier one in every column but the table's own generated key. Duplicates of the source files are removed before the warehouse is built; the data-quality report counts them.

### Columns

<details>
<summary>dim_date</summary>

| Column | Type in pandas | Missing | Distinct values |
|---|---|---:|---:|
| `date_key` | int64 | 0 | 633 |
| `full_date` | object | 0 | 633 |
| `year` | int64 | 0 | 2 |
| `quarter` | int64 | 0 | 4 |
| `month` | int64 | 0 | 12 |
| `month_name` | str | 0 | 12 |
| `calendar_month` | str | 0 | 21 |
| `day_of_month` | int64 | 0 | 31 |
| `day_of_week` | int64 | 0 | 7 |
| `day_name` | str | 0 | 7 |
| `iso_week` | int64 | 0 | 52 |
| `is_weekend` | int64 | 0 | 2 |

</details>

<details>
<summary>dim_customer</summary>

| Column | Type in pandas | Missing | Distinct values |
|---|---|---:|---:|
| `customer_key` | int64 | 0 | 400 |
| `customer_id` | str | 0 | 400 |
| `customer_unique_id` | str | 0 | 340 |
| `zip_code_prefix` | str | 0 | 47 |
| `city` | str | 0 | 12 |
| `state` | str | 0 | 11 |
| `latitude` | float64 | 100 | 35 |
| `longitude` | float64 | 100 | 35 |

</details>

<details>
<summary>dim_seller</summary>

| Column | Type in pandas | Missing | Distinct values |
|---|---|---:|---:|
| `seller_key` | int64 | 0 | 25 |
| `seller_id` | str | 0 | 25 |
| `zip_code_prefix` | str | 0 | 21 |
| `city` | str | 0 | 12 |
| `state` | str | 0 | 11 |
| `latitude` | float64 | 11 | 13 |
| `longitude` | float64 | 11 | 13 |

</details>

<details>
<summary>dim_product</summary>

| Column | Type in pandas | Missing | Distinct values |
|---|---|---:|---:|
| `product_key` | int64 | 0 | 80 |
| `product_id` | str | 0 | 80 |
| `category_name` | str | 0 | 14 |
| `category_name_english` | str | 0 | 14 |
| `name_length` | float64 | 3 | 44 |
| `description_length` | float64 | 3 | 77 |
| `photos_qty` | float64 | 3 | 8 |
| `weight_g` | float64 | 2 | 78 |
| `length_cm` | float64 | 2 | 57 |
| `height_cm` | float64 | 2 | 59 |
| `width_cm` | float64 | 2 | 58 |
| `volume_cm3` | float64 | 2 | 78 |

</details>

<details>
<summary>fact_orders</summary>

| Column | Type in pandas | Missing | Distinct values |
|---|---|---:|---:|
| `order_key` | int64 | 0 | 400 |
| `order_id` | str | 0 | 400 |
| `customer_key` | int64 | 0 | 400 |
| `order_status` | str | 0 | 8 |
| `purchase_date_key` | int64 | 0 | 292 |
| `approved_date_key` | float64 | 13 | 290 |
| `delivered_carrier_date_key` | float64 | 33 | 284 |
| `delivered_customer_date_key` | float64 | 51 | 266 |
| `estimated_delivery_date_key` | int64 | 0 | 281 |
| `purchase_ts` | datetime64[us] | 0 | 400 |
| `approved_ts` | datetime64[us] | 13 | 387 |
| `delivered_carrier_ts` | datetime64[us] | 33 | 367 |
| `delivered_customer_ts` | datetime64[us] | 51 | 349 |
| `estimated_delivery_date` | object | 0 | 281 |
| `item_count` | int64 | 0 | 4 |
| `seller_count` | int64 | 0 | 4 |
| `items_price_total` | float64 | 0 | 384 |
| `freight_total` | float64 | 0 | 372 |
| `payment_count` | int64 | 0 | 2 |
| `payment_total` | float64 | 0 | 400 |
| `review_count` | int64 | 0 | 3 |
| `review_score_avg` | float64 | 8 | 8 |
| `is_delivered` | int64 | 0 | 2 |
| `delivery_days` | float64 | 51 | 318 |
| `delivery_vs_estimate_days` | float64 | 51 | 45 |
| `is_late` | float64 | 51 | 2 |

</details>

<details>
<summary>fact_order_items</summary>

| Column | Type in pandas | Missing | Distinct values |
|---|---|---:|---:|
| `order_key` | int64 | 0 | 385 |
| `order_item_id` | int64 | 0 | 3 |
| `order_id` | str | 0 | 385 |
| `product_key` | int64 | 0 | 80 |
| `seller_key` | int64 | 0 | 25 |
| `customer_key` | int64 | 0 | 385 |
| `purchase_date_key` | int64 | 0 | 285 |
| `shipping_limit_ts` | datetime64[us] | 0 | 385 |
| `price` | float64 | 0 | 464 |
| `freight_value` | float64 | 0 | 445 |

</details>

<details>
<summary>fact_payments</summary>

| Column | Type in pandas | Missing | Distinct values |
|---|---|---:|---:|
| `order_key` | int64 | 0 | 400 |
| `payment_sequential` | int64 | 0 | 2 |
| `order_id` | str | 0 | 400 |
| `customer_key` | int64 | 0 | 400 |
| `purchase_date_key` | int64 | 0 | 292 |
| `payment_type` | str | 0 | 5 |
| `payment_installments` | int64 | 0 | 10 |
| `payment_value` | float64 | 0 | 427 |

</details>

<details>
<summary>fact_reviews</summary>

| Column | Type in pandas | Missing | Distinct values |
|---|---|---:|---:|
| `review_id` | str | 0 | 396 |
| `order_key` | int64 | 0 | 392 |
| `order_id` | str | 0 | 392 |
| `customer_key` | int64 | 0 | 392 |
| `review_score` | int64 | 0 | 5 |
| `has_title` | int64 | 0 | 2 |
| `has_comment` | int64 | 0 | 2 |
| `creation_date_key` | int64 | 0 | 292 |
| `answer_ts` | datetime64[us] | 0 | 397 |
| `response_hours` | float64 | 0 | 387 |

</details>

### Missing values

| Table | Column | Missing | Share |
|---|---|---:|---:|
| dim_seller | latitude | 11 | 44.0% |
| dim_seller | longitude | 11 | 44.0% |
| dim_customer | latitude | 100 | 25.0% |
| dim_customer | longitude | 100 | 25.0% |
| fact_orders | delivered_customer_date_key | 51 | 12.8% |
| fact_orders | delivered_customer_ts | 51 | 12.8% |
| fact_orders | delivery_days | 51 | 12.8% |
| fact_orders | delivery_vs_estimate_days | 51 | 12.8% |
| fact_orders | is_late | 51 | 12.8% |
| fact_orders | delivered_carrier_date_key | 33 | 8.2% |
| fact_orders | delivered_carrier_ts | 33 | 8.2% |
| dim_product | description_length | 3 | 3.8% |
| dim_product | name_length | 3 | 3.8% |
| dim_product | photos_qty | 3 | 3.8% |
| fact_orders | approved_date_key | 13 | 3.2% |
| fact_orders | approved_ts | 13 | 3.2% |
| dim_product | height_cm | 2 | 2.5% |
| dim_product | length_cm | 2 | 2.5% |
| dim_product | volume_cm3 | 2 | 2.5% |
| dim_product | weight_g | 2 | 2.5% |
| dim_product | width_cm | 2 | 2.5% |
| fact_orders | review_score_avg | 8 | 2.0% |

Missing dates belong to orders that did not get that far, for example canceled ones. The analysis leaves missing values out of each calculation and never fills them.

### Relations

| Table | points to | Orphans | Never referred to | Most rows per key |
|---|---|---:|---:|---:|
| `fact_orders` | `dim_customer` | 0 | 0 | 1 |
| `fact_order_items` | `fact_orders` | 0 | 15 | 3 |
| `fact_order_items` | `dim_product` | 0 | 0 | 14 |
| `fact_order_items` | `dim_seller` | 0 | 0 | 30 |
| `fact_payments` | `fact_orders` | 0 | 0 | 2 |
| `fact_reviews` | `fact_orders` | 0 | 8 | 2 |

### Values that need care

| Case | Rows | Of | Treatment |
|---|---:|---:|---|
| Orders without items | 15 | 400 | Left out of order values |
| Orders without payment | 1 | 400 | Left out of payment analysis |
| Status delivered but no delivery date | 5 | 354 | Not counted as delivered, as in the KPI views |
| Handed over before the approval was recorded | 0 | 349 | Kept, as in the KPI views |
| Promised date before the purchase | 0 | 400 | Kept |
| Items with free freight | 0 | 467 | Kept: free freight is an offer, not an error |
| Items that repeat another item of the order | 46 | 467 | Kept: the source has one row per piece |
| Items without a known distance | 268 | 467 | Left out of distance analysis |
| Payments with 0 installments | 0 | 427 | Left out of installment analysis |

## 3. Orders and sales

![Orders and item value by month](eda_charts_synthetic/orders_by_month.png)

Item value is the revenue measure of this report: the prices of all items, without freight and including canceled orders, as in the KPI views. All months have enough orders for the trends.

| Year | Months with orders | Orders | Item value |
|---|---:|---:|---:|
| 2017 | 12 | 241 | R$ 209,897.39 |
| 2018 | 8 | 159 | R$ 144,220.83 |

| Month | Orders | Item value | Average order value | On time | Delivery days |
|---|---:|---:|---:|---:|---:|
| 2017-01 | 20 | R$ 17,579.70 | R$ 878.99 | 70.6% | 17.68 |
| 2017-02 | 18 | R$ 21,483.42 | R$ 1,193.52 | 72.2% | 19.83 |
| 2017-03 | 29 | R$ 28,921.65 | R$ 1,032.92 | 71.4% | 16.74 |
| 2017-04 | 22 | R$ 18,502.66 | R$ 881.08 | 60.0% | 19.13 |
| 2017-05 | 23 | R$ 15,209.04 | R$ 724.24 | 77.8% | 20.77 |
| 2017-06 | 17 | R$ 10,360.64 | R$ 690.71 | 71.4% | 19.19 |
| 2017-07 | 22 | R$ 21,279.74 | R$ 967.26 | 73.7% | 14.84 |
| 2017-08 | 17 | R$ 12,721.08 | R$ 748.30 | 52.9% | 18.55 |
| 2017-09 | 20 | R$ 19,588.57 | R$ 1,030.98 | 73.7% | 16.30 |
| 2017-10 | 14 | R$ 13,313.06 | R$ 950.93 | 76.9% | 14.51 |
| 2017-11 | 19 | R$ 13,973.98 | R$ 776.33 | 75.0% | 16.13 |
| 2017-12 | 20 | R$ 16,963.85 | R$ 892.83 | 81.3% | 14.12 |
| 2018-01 | 15 | R$ 14,456.04 | R$ 963.74 | 50.0% | 17.38 |
| 2018-02 | 20 | R$ 15,948.79 | R$ 938.16 | 85.7% | 14.14 |
| 2018-03 | 22 | R$ 20,837.05 | R$ 992.24 | 52.9% | 18.17 |
| 2018-04 | 25 | R$ 26,569.28 | R$ 1,107.05 | 66.7% | 16.96 |
| 2018-05 | 19 | R$ 17,499.35 | R$ 921.02 | 68.4% | 19.53 |
| 2018-06 | 28 | R$ 25,495.70 | R$ 910.56 | 65.2% | 18.77 |
| 2018-07 | 19 | R$ 13,548.44 | R$ 752.69 | 70.6% | 17.65 |
| 2018-08 | 11 | R$ 9,866.18 | R$ 896.93 | 62.5% | 20.39 |

### Order status

![Orders by status](eda_charts_synthetic/order_status.png)

### Order value and size

![How much an order is worth](eda_charts_synthetic/order_values.png)

| Items in the order | Orders | Share |
|---|---:|---:|
| 1 | 316 | 82.1% |
| 2 | 56 | 14.5% |
| 3 | 13 | 3.4% |

31 orders came from more than one seller.

### Time of purchase

![When customers order](eda_charts_synthetic/purchase_times.png)

Times are those of the source, which does not name a time zone.

## 4. Delivery and logistics

![Delivery performance by month](eda_charts_synthetic/delivery_by_month.png)

| Delivery result | Orders | Reviews | Average review score |
|---|---:|---:|---:|
| 8+ days early | 158 | 156 | 2.99 |
| 0-7 days early | 83 | 81 | 3.02 |
| 1-7 days late | 65 | 64 | 3.13 |
| 8+ days late | 43 | 45 | 3.09 |
| not delivered | 51 | 51 | 3.33 |

![Review score by delivery result](eda_charts_synthetic/reviews.png)

### Delivery time

![How long delivery takes](eda_charts_synthetic/delivery_days.png)

![Where the delivery time is spent](eda_charts_synthetic/stages.png)

### Promised and actual delivery

![Delivery compared with the promised date](eda_charts_synthetic/delay.png)

![Promised and actual delivery time](eda_charts_synthetic/promise.png)

| Delivered orders | Orders | Promised days (median) | Delivery days (median) | Handling days (median) | Transit days (median) | Freight (median) | Review score (mean) |
|---|---:|---:|---:|---:|---:|---:|---:|
| On time | 241 | 28.0 | 14.6 | 2.5 | 10.4 | R$ 32.17 | 3.00 |
| Late | 108 | 15.0 | 23.4 | 2.9 | 19.7 | R$ 36.33 | 3.12 |

### By customer state

![On-time share by customer state](eda_charts_synthetic/on_time_by_state.png)

| State | Orders | Delivered | Late | On time | Delivery days | Freight | Review score |
|---|---:|---:|---:|---:|---:|---:|---:|
| SP | 58 | 51 | 13 | 74.5% | 17.69 | 4.5% | 3.16 |
| DF | 42 | 34 | 12 | 64.7% | 17.98 | 3.9% | 2.98 |
| CE | 41 | 37 | 11 | 70.3% | 17.68 | 3.8% | 3.10 |
| GO | 41 | 36 | 11 | 69.4% | 16.94 | 3.7% | 3.12 |
| PR | 39 | 34 | 10 | 70.6% | 18.15 | 3.8% | 2.89 |
| RJ | 38 | 36 | 11 | 69.4% | 17.68 | 3.6% | 2.97 |
| BA | 35 | 29 | 9 | 69.0% | 17.13 | 3.4% | 3.44 |
| PE | 33 | 29 | 7 | 75.9% | 17.03 | 4.0% | 3.24 |
| RS | 31 | 27 | 8 | 70.4% | 16.84 | 4.6% | 2.72 |
| MG | 24 | 21 | 11 | 47.6% | 19.08 | 3.0% | 3.13 |
| SC | 18 | 15 | 5 | 66.7% | 16.17 | 4.3% | 3.06 |

### Freight

![Freight and punctuality](eda_charts_synthetic/freight.png)

| Freight per order in R$ | Delivered orders | Delivery days (median) | Late |
|---|---:|---:|---:|
| 0.35 to 14.75 | 70 | 18.0 | 24.3% |
| 14.75 to 28.70 | 70 | 18.0 | 27.1% |
| 28.70 to 40.07 | 69 | 18.6 | 34.8% |
| 40.07 to 52.99 | 70 | 19.2 | 42.9% |
| 52.99 to 104.68 | 70 | 16.4 | 25.7% |

## 5. Customers and sellers

### Demand by region

![Where customers are and how punctual delivery is](eda_charts_synthetic/map.png)

![Orders by customer state](eda_charts_synthetic/orders_by_state.png)

### Repeat purchases

58 of 340 customers (17.1%) ordered more than once. The median time between two orders of a customer is 185 days.

| Customer segment | Customers | Share of customers | Item value | Share of value |
|---|---:|---:|---:|---:|
| Repeat, high spending | 36 | 10.9% | R$ 73,987.86 | 20.9% |
| Repeat, other | 22 | 6.7% | R$ 23,124.30 | 6.5% |
| One order, high spending | 47 | 14.3% | R$ 83,817.93 | 23.7% |
| One order, other | 224 | 68.1% | R$ 173,188.13 | 48.9% |

High spending means the top quarter of the customers by item value. Customers whose orders have no items are left out.

### Concentration

![How concentrated sales are](eda_charts_synthetic/concentration.png)

|  | Largest 1% | Largest 10% | Gini coefficient |
|---|---:|---:|---:|
| Sellers | 7.3% | 13.4% | 0.20 |
| Customers | 2.6% | 22.7% | 0.32 |

Share of the item value. A Gini coefficient of 0 means that all are equal.

### Seller performance

![Sellers by volume and punctuality](eda_charts_synthetic/sellers.png)

| Punctuality | Sellers | Delivered | Late | Item value |
|---|---:|---:|---:|---:|
| as expected | 21 | 343 | 107 | R$ 316,556.97 |
| too few deliveries to rate | 4 | 35 | 12 | R$ 37,561.25 |

The 10 sellers with the most orders:

| Seller | State | Orders | On time | Handling days | Item value | Punctuality |
|---|---|---:|---:|---:|---:|---|
| ee0caeb5ecfedb992790cebdbfddc3d9 | GO | 26 | 75.0% | 2.53 | R$ 21,522.77 | as expected |
| 6651529e8268690ba43825b559e4b671 | RS | 25 | 78.3% | 2.68 | R$ 20,511.90 | as expected |
| 13432e611ca3c4480279b6a68f9797b0 | SC | 24 | 61.9% | 2.55 | R$ 20,700.64 | as expected |
| 42deffccf86c2ca2e08596db1d870966 | SP | 23 | 61.9% | 2.48 | R$ 25,874.93 | as expected |
| 2dea94930658663a698c206fe1a47e10 | RJ | 21 | 61.9% | 2.80 | R$ 19,697.26 | as expected |
| eb1fa9f2d10bd1d03317347038f16a81 | BA | 21 | 84.2% | 2.94 | R$ 17,224.65 | as expected |
| 587ef3446f3f920c98b8e4cc1bc044fc | SP | 20 | 64.7% | 2.40 | R$ 18,661.47 | as expected |
| b386f7a4c991603f28c13091444d610b | MG | 20 | 42.1% | 2.74 | R$ 18,040.09 | as expected |
| dbccc47709e9db0adf46529061ee411a | SP | 20 | 58.8% | 2.27 | R$ 16,788.52 | as expected |
| ae9bec3635c7936c5b9962c6e61fecc0 | SP | 18 | 80.0% | 2.62 | R$ 17,105.36 | as expected |

## 6. Products and payments

![Item value by product category](eda_charts_synthetic/categories.png)

| Category | Items | Item value | Share | Cumulated | Average price | Median price | Freight |
|---|---:|---:|---:|---:|---:|---:|---:|
| telephony | 71 | R$ 56,980.58 | 16.1% | 16.1% | R$ 802.54 | R$ 827.33 | 3.4% |
| garden_tools | 62 | R$ 46,735.48 | 13.2% | 29.3% | R$ 753.80 | R$ 760.08 | 4.0% |
| perfumery | 50 | R$ 38,318.18 | 10.8% | 40.1% | R$ 766.36 | R$ 705.34 | 3.8% |
| sports_leisure | 51 | R$ 37,999.04 | 10.7% | 50.8% | R$ 745.08 | R$ 790.17 | 4.0% |
| computers_accessories | 47 | R$ 33,227.23 | 9.4% | 60.2% | R$ 706.96 | R$ 763.25 | 4.5% |
| auto | 38 | R$ 27,680.19 | 7.8% | 68.0% | R$ 728.43 | R$ 740.82 | 4.1% |
| bed_bath_table | 34 | R$ 26,425.28 | 7.5% | 75.5% | R$ 777.21 | R$ 803.21 | 3.8% |
| health_beauty | 22 | R$ 18,439.32 | 5.2% | 80.7% | R$ 838.15 | R$ 851.56 | 3.5% |
| watches_gifts | 21 | R$ 16,025.97 | 4.5% | 85.2% | R$ 763.14 | R$ 624.69 | 3.6% |
| toys | 17 | R$ 14,763.09 | 4.2% | 89.4% | R$ 868.42 | R$ 828.86 | 3.1% |

![Item prices by product category](eda_charts_synthetic/prices.png)

### Payment types

![Payment value by type](eda_charts_synthetic/payment_types.png)

| Type | Orders | Payments | Value | Share | Installments |
|---|---:|---:|---:|---:|---:|
| credit_card | 290 | 290 | R$ 260,291.12 | 70.6% | 5.39 |
| boleto | 76 | 76 | R$ 75,390.21 | 20.5% | 1.00 |
| voucher | 51 | 51 | R$ 25,410.17 | 6.9% | 1.00 |
| debit_card | 9 | 9 | R$ 7,402.00 | 2.0% | 1.00 |
| not_defined | 1 | 1 | R$ 0.00 | 0.0% | 1.00 |

### Installments and order value

![Credit-card installments](eda_charts_synthetic/installments.png)

| Order paid with | Orders | Median value | Average value |
|---|---:|---:|---:|
| credit_card | 263 | R$ 919.49 | R$ 926.53 |
| boleto | 76 | R$ 1,004.09 | R$ 991.98 |
| credit_card + voucher | 27 | R$ 816.77 | R$ 845.38 |
| voucher | 24 | R$ 692.45 | R$ 799.93 |
| debit_card | 9 | R$ 922.29 | R$ 822.44 |

## 7. Statistics

### Distributions

| Measure | Values | Mean | Std. dev. | Min | 25% | Median | 75% | 95% | Max | Shape |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Item value per order (R$) | 385 | 919.79 | 535.07 | 10.12 | 529.48 | 922.30 | 1,225.57 | 1,892.63 | 2,995.83 | moderately skewed to the right |
| Freight per order (R$) | 385 | 35.69 | 21.90 | 0.35 | 19.09 | 34.22 | 49.81 | 77.31 | 112.60 | moderately skewed to the right |
| Item price (R$) | 467 | 758.28 | 401.55 | 10.12 | 416.88 | 773.41 | 1,098.79 | 1,374.29 | 1,491.99 | roughly symmetric |
| Payment value (R$) | 427 | 862.98 | 567.61 | 0.00 | 407.61 | 858.56 | 1,221.04 | 1,884.46 | 3,065.60 | moderately skewed to the right |
| Delivery days | 349 | 17.53 | 6.74 | 3.90 | 11.35 | 17.98 | 23.16 | 27.75 | 30.73 | roughly symmetric |
| Promised days | 349 | 23.19 | 7.58 | 10.00 | 16.00 | 23.00 | 30.00 | 34.00 | 35.00 | roughly symmetric |
| Days after the promise | 349 | -5.65 | 10.32 | -27.00 | -14.00 | -6.00 | 3.00 | 11.60 | 17.00 | roughly symmetric |
| Review score | 392 | 3.08 | 1.37 | 1.00 | 2.00 | 3.00 | 4.00 | 5.00 | 5.00 | roughly symmetric |

### Outliers

![Spread and outliers of order measures](eda_charts_synthetic/outliers.png)

| Measure | Scale | Usual range | Below | Above | Share |
|---|---|---:|---:|---:|---:|
| Item value per order (R$) | linear | -514.65 to 2,269.70 | 0 | 10 | 2.60% |
| Freight per order (R$) | linear | -26.99 to 95.89 | 0 | 3 | 0.78% |
| Item price (R$) | linear | -605.98 to 2,121.64 | 0 | 0 | 0.00% |
| Payment value (R$) | linear | -812.53 to 2,441.17 | 0 | 7 | 1.64% |
| Delivery days | linear | -6.37 to 40.88 | 0 | 0 | 0.00% |
| Promised days | linear | -5.00 to 51.00 | 0 | 0 | 0.00% |
| Days after the promise | linear | -39.50 to 28.50 | 0 | 0 | 0.00% |

Tukey's rule: more than 1.5 interquartile ranges outside the middle half. Outliers are counted and kept, because an expensive or slow order is still an order.

### Correlations

![Which order measures move together](eda_charts_synthetic/correlations.png)

Two measures that move together do not have to cause each other. Some pairs are linked by definition: delivery time contains handling and transit time.

### Trends

| Per month | Change | 95% interval | Months |
|---|---:|---:|---:|
| Orders per month | -0.08 | -0.43 to 0.33 | 20 |
| On-time share per month | -0.23 | -0.94 to 0.70 | 20 |
| Delivery time per month | -0.03 | -0.20 to 0.21 | 20 |

### Tests

| Question | Values | Effect | p | p corrected | Result |
|---|---:|---:|---:|---:|---|
| Do late orders get different reviews? | 341 | Cliff's delta 0.05 | 0.431 | 1.000 | not found |
| Do sellers take longer to hand over late orders? | 349 | Cliff's delta 0.08 | 0.255 | 1.000 | not found |
| Are late orders longer with the carrier? | 349 | Cliff's delta 0.67 | < 0.001 | < 0.001 | supported |
| Was less time promised for late orders? | 349 | Cliff's delta -0.73 | < 0.001 | < 0.001 | supported |
| Do late orders cost a different freight? | 349 | Cliff's delta 0.07 | 0.285 | 1.000 | not found |
| Does expensive freight mean faster or slower delivery? | 349 | Spearman's rho 0.00 | 0.938 | 1.000 | not found |
| Do longer distances take longer? | 156 | Spearman's rho -0.07 | 0.381 | 1.000 | not found |
| Does punctuality differ between states? | 349 | Cramér's V 0.13 | 0.791 | 1.000 | not found |
| Does punctuality differ between sellers? | 343 | Cramér's V 0.25 | 0.376 | 1.000 | not found |
| Are larger card payments split into more installments? | 290 | Spearman's rho -0.02 | 0.755 | 1.000 | not found |
| Does demand rise or fall? | 20 | Kendall's tau -0.10 | 0.534 | 1.000 | not found |
| Does punctuality change over time? | 20 | Kendall's tau -0.10 | 0.558 | 1.000 | not found |
| Does delivery get faster or slower? | 20 | Kendall's tau -0.03 | 0.873 | 1.000 | not found |

An effect is supported if its p-value, corrected for all tests of this table (Holm), is below 0.05 and it is not too small to matter (at least Cliff's delta 0.147, Spearman's rho 0.1, Cramér's V 0.1).

## 8. Agreement with the KPI views

The KPIs in this report come from the SQL views. Python added up the loaded rows once more, and every value agrees. Otherwise there would be no report.

| View | Rows | Compared values | Differences |
|---|---:|---:|---:|
| `kpi_overview` | 1 | 14 | 0 |
| `kpi_by_month` | 20 | 220 | 0 |
| `kpi_by_customer_state` | 11 | 121 | 0 |
| `kpi_delivery_stages_by_month` | 20 | 80 | 0 |
| `kpi_by_route` | 108 | 1,080 | 0 |
| `kpi_by_seller` | 25 | 225 | 0 |
| `kpi_by_category` | 14 | 84 | 0 |
| `kpi_by_delivery_result` | 5 | 15 | 0 |
| `kpi_by_payment_type` | 5 | 25 | 0 |
| `kpi_by_order_status` | 8 | 32 | 0 |
