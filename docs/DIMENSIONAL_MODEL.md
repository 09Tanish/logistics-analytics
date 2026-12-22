# Dimensional model (`olist_warehouse`)

The warehouse layer is a star schema built from the staging layer by
`sql/warehouse/*.sql` (`olist-pipeline warehouse`). It is fully rebuilt on each
run. Column details are in [DATA_DICTIONARY.md](DATA_DICTIONARY.md).

> **Scope.** Phase 1 delivers the model and its loading. The analytical SQL
> (KPIs, views, reports) belongs to Phase 2 and is **not** implemented here.

## Diagram

```mermaid
erDiagram
    dim_customer ||--o{ fact_orders : "customer_key"
    dim_date     ||--o{ fact_orders : "purchase / approved / carrier / delivered / estimated date keys"
    fact_orders  ||--o{ fact_order_items : "order_key"
    fact_orders  ||--o{ fact_payments : "order_key"
    fact_orders  ||--o{ fact_reviews : "order_key"
    dim_product  ||--o{ fact_order_items : "product_key"
    dim_seller   ||--o{ fact_order_items : "seller_key"
    dim_customer ||--o{ fact_order_items : "customer_key"
    dim_customer ||--o{ fact_payments : "customer_key"
    dim_customer ||--o{ fact_reviews : "customer_key"
    dim_date     ||--o{ fact_order_items : "purchase_date_key"
    dim_date     ||--o{ fact_payments : "purchase_date_key"
    dim_date     ||--o{ fact_reviews : "creation_date_key"
```

## Facts

| Fact table | Grain (one row per …) | Primary key | Measures | Dimension keys |
|---|---|---|---|---|
| `fact_orders` | order | `order_key` (unique `order_id`) | item_count, seller_count, items_price_total, freight_total, payment_count, payment_total, review_count, review_score_avg, is_delivered, delivery_days, delivery_vs_estimate_days, is_late | customer, 5 date roles |
| `fact_order_items` | item within an order | (`order_key`, `order_item_id`) | price, freight_value | order, product, seller, customer, purchase date |
| `fact_payments` | payment record of an order | (`order_key`, `payment_sequential`) | payment_value, payment_installments | order, customer, purchase date |
| `fact_reviews` | (review, order) pair | (`review_id`, `order_key`) | review_score, has_title, has_comment, response_hours | order, customer, creation date |

`fact_order_items`, `fact_payments` and `fact_reviews` reference
`fact_orders.order_key`. `fact_orders` therefore also acts as the order
dimension: order attributes (status, timestamps) are stored once, at order
grain.

## Dimensions

| Dimension | Grain | Surrogate key | Natural key | Notes |
|---|---|---|---|---|
| `dim_date` | calendar day | `date_key` (INT yyyymmdd) | `full_date` | Covers every date referenced by a fact. Role-played by five order dates. |
| `dim_customer` | `customer_id` | `customer_key` | `customer_id` | `customer_unique_id` groups a person's ids. Coordinates from the zip prefix (may be NULL). |
| `dim_seller` | seller | `seller_key` | `seller_id` | Coordinates from the zip prefix (may be NULL). |
| `dim_product` | product | `product_key` | `product_id` | Missing category → `'unknown'`. `volume_cm3` derived. |

Surrogate keys are `INT UNSIGNED AUTO_INCREMENT`. Because the warehouse is
rebuilt from scratch and rows are inserted in natural-key order, keys are
stable for identical input data. They are **not** stable across different
data versions, so consumers should join on keys within one build only.

## Cardinality (observed and modelled)

| Relationship | Modelled as | Observed in the real data |
|---|---|---|
| customer_id → orders | 1 : 0..n | 1 : 1 (99,441 ids, 99,441 orders) |
| customer_unique_id → customer_id | 1 : 1..n | 1 : n |
| order → items | 1 : 0..n | up to 21 items; 775 orders have none |
| order → payments | 1 : 0..n | up to 29 records; 1 order has none |
| order → reviews | 1 : 0..n | up to 3 reviews; 768 orders have none |
| review_id → orders | 1 : 1..n | up to 3 orders share a `review_id` |
| product / seller → items | 1 : 0..n | 1 : n |
| zip prefix → geolocation points | 1 : 0..n | 1 : n |
| category → products | 1 : 0..n | 1 : n |

The model **never assumes one-to-one**, even where the real data happens to be
one-to-one (for example `customer_id` → order): `staging.orders.customer_id` is
indexed but not unique, and a warning-level DQ check reports if that changes.

The "observed" figures are structural counts from a profiling run on the
original files (see the Phase 1 audit). They are not business findings.

## Design decisions

1. **No fan-out.** In `fact_orders`, item, payment and review measures are
   aggregated per order in sub-queries *before* joining to orders. Joining
   items and payments directly would multiply rows (an order with 3 items and 2
   payments would count each payment 3 times). DQ checks
   `warehouse.fact_orders.*_no_fanout` verify that order-level totals equal
   line-level totals.
2. **Reviews keep the (review, order) grain.** `review_id` is not unique in the
   source, so a review cannot be a dimension keyed by `review_id` alone.
3. **Delivery measures only for delivered orders.** `delivery_days`,
   `delivery_vs_estimate_days` and `is_late` are NULL unless the status is
   `delivered` *and* a delivery date exists. `is_late` compares the delivery
   date with the estimated delivery date (date precision).
4. **Location as attributes.** The geolocation table has many points per zip
   prefix and no key. Staging reduces it to one location per prefix
   (`zip_code_locations`), which is copied onto `dim_customer` and
   `dim_seller`. A missing location is NULL, never guessed.
5. **Category translation is in `dim_product`.** The English name is resolved
   in staging, including the two categories missing from the official file.
6. **Unknown members.** A product without category gets `'unknown'`. Every
   other foreign key in the facts is NOT NULL and enforced, because staging
   quarantines orphans before the warehouse is built.
7. **Dates as integer keys.** `yyyymmdd` keys are readable and join to
   `dim_date`. NULL means the event has not happened (for example not yet
   delivered).

## Rebuild and verification

```text
olist-pipeline warehouse   # drop + create + load (3 scripts)
olist-pipeline quality     # includes 17 warehouse checks
```

The warehouse checks cover row counts against staging, unique natural keys,
sum reconciliation (no fan-out) and missing coordinates. See
[DATA_QUALITY.md](DATA_QUALITY.md).
