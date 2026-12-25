-- =====================================================================
-- KPI views on the star schema. docs/KPIS.md defines every column.
--
-- 01_warehouse_tables.sql drops these views first and this script creates
-- them last, so they exist only while the warehouse is complete: a failed
-- build gives an error, never partial KPIs.
--
-- Conventions
--   * order_measures holds the definitions that several KPIs share, one row
--     per order. The kpi_* views add its rows up.
--   * The detail_* views list the rows behind the KPIs, for drill-down.
--   * Ratios divide totals and are rounded once, at the end. Never use AVG():
--     TiDB rounds it earlier than MySQL, so the engines would disagree.
--   * A ratio is NULL if there is nothing to divide by, for example in a month
--     without deliveries.
--   * Rows have no fixed order: use ORDER BY when reading.
--   * SQL SECURITY INVOKER: a view never shows more than its reader may read.
-- =====================================================================

-- One row per order. NULL means "does not apply", so COUNT() and SUM() skip it:
--   delivery_days, delivery_vs_estimate_days : NULL unless delivered
--   days_late                                : NULL unless delivered late
--   *_seconds                                : NULL unless delivered with all
--       four timestamps, so the three stages always cover the same orders
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.order_measures AS
SELECT
    o.order_key,
    d.full_date AS purchase_date,
    d.calendar_month,
    COALESCE(c.state, 'unknown') AS customer_state,
    o.order_status,
    o.delivery_days,
    o.delivery_vs_estimate_days,
    CASE WHEN o.is_late = 1 THEN o.delivery_vs_estimate_days END AS days_late,
    CASE WHEN o.delivery_vs_estimate_days IS NULL THEN 5
         WHEN o.delivery_vs_estimate_days <= -8 THEN 1
         WHEN o.delivery_vs_estimate_days <= 0 THEN 2
         WHEN o.delivery_vs_estimate_days <= 7 THEN 3
         ELSE 4 END AS delivery_result_order,
    CASE WHEN o.delivery_vs_estimate_days IS NULL THEN 'not delivered'
         WHEN o.delivery_vs_estimate_days <= -8 THEN '8+ days early'
         WHEN o.delivery_vs_estimate_days <= 0 THEN '0-7 days early'
         WHEN o.delivery_vs_estimate_days <= 7 THEN '1-7 days late'
         ELSE '8+ days late' END AS delivery_result,
    CASE WHEN o.is_delivered = 1
              AND o.approved_ts IS NOT NULL AND o.delivered_carrier_ts IS NOT NULL
         THEN TIMESTAMPDIFF(SECOND, o.purchase_ts, o.approved_ts)
         END AS approval_seconds,
    CASE WHEN o.is_delivered = 1
              AND o.approved_ts IS NOT NULL AND o.delivered_carrier_ts IS NOT NULL
         THEN TIMESTAMPDIFF(SECOND, o.approved_ts, o.delivered_carrier_ts)
         END AS handling_seconds,
    CASE WHEN o.is_delivered = 1
              AND o.approved_ts IS NOT NULL AND o.delivered_carrier_ts IS NOT NULL
         THEN TIMESTAMPDIFF(SECOND, o.delivered_carrier_ts, o.delivered_customer_ts)
         END AS transit_seconds,
    o.items_price_total AS item_value,
    o.freight_total AS freight_value,
    COALESCE(r.reviews, 0) AS reviews,
    COALESCE(r.score_total, 0) AS review_score_total
FROM {{warehouse}}.fact_orders AS o
JOIN {{warehouse}}.dim_date AS d ON d.date_key = o.purchase_date_key
JOIN {{warehouse}}.dim_customer AS c ON c.customer_key = o.customer_key
LEFT JOIN (
    SELECT order_key, COUNT(*) AS reviews, SUM(review_score) AS score_total
    FROM {{warehouse}}.fact_reviews
    GROUP BY order_key
) AS r ON r.order_key = o.order_key;

-- Always one row: the whole dataset.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_overview AS
SELECT
    MIN(purchase_date) AS first_order_date,
    MAX(purchase_date) AS last_order_date,
    COUNT(*) AS orders,
    COUNT(delivery_days) AS delivered_orders,
    COUNT(days_late) AS late_orders,
    ROUND(100 * (COUNT(delivery_days) - COUNT(days_late))
          / NULLIF(COUNT(delivery_days), 0), 1) AS on_time_pct,
    ROUND(SUM(delivery_days) / COUNT(delivery_days), 2) AS avg_delivery_days,
    ROUND(SUM(days_late) / COUNT(days_late), 2) AS avg_days_late,
    ROUND(SUM(approval_seconds) / (86400 * COUNT(approval_seconds)), 2) AS avg_approval_days,
    ROUND(SUM(handling_seconds) / (86400 * COUNT(handling_seconds)), 2) AS avg_handling_days,
    ROUND(SUM(transit_seconds) / (86400 * COUNT(transit_seconds)), 2) AS avg_transit_days,
    SUM(item_value) AS item_value,
    SUM(freight_value) AS freight_value,
    ROUND(100 * SUM(freight_value) / NULLIF(SUM(item_value), 0), 1) AS freight_pct,
    CAST(SUM(reviews) AS SIGNED) AS reviews,
    ROUND(SUM(review_score_total) / NULLIF(SUM(reviews), 0), 2) AS avg_review_score
FROM {{warehouse}}.order_measures;

-- One row per month of purchase.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_by_month AS
SELECT
    calendar_month,
    COUNT(*) AS orders,
    COUNT(delivery_days) AS delivered_orders,
    COUNT(days_late) AS late_orders,
    ROUND(100 * (COUNT(delivery_days) - COUNT(days_late))
          / NULLIF(COUNT(delivery_days), 0), 1) AS on_time_pct,
    ROUND(SUM(delivery_days) / COUNT(delivery_days), 2) AS avg_delivery_days,
    ROUND(SUM(days_late) / COUNT(days_late), 2) AS avg_days_late,
    SUM(item_value) AS item_value,
    SUM(freight_value) AS freight_value,
    ROUND(100 * SUM(freight_value) / NULLIF(SUM(item_value), 0), 1) AS freight_pct,
    CAST(SUM(reviews) AS SIGNED) AS reviews,
    ROUND(SUM(review_score_total) / NULLIF(SUM(reviews), 0), 2) AS avg_review_score
FROM {{warehouse}}.order_measures
GROUP BY calendar_month;

-- One row per customer state.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_by_customer_state AS
SELECT
    customer_state,
    COUNT(*) AS orders,
    COUNT(delivery_days) AS delivered_orders,
    COUNT(days_late) AS late_orders,
    ROUND(100 * (COUNT(delivery_days) - COUNT(days_late))
          / NULLIF(COUNT(delivery_days), 0), 1) AS on_time_pct,
    ROUND(SUM(delivery_days) / COUNT(delivery_days), 2) AS avg_delivery_days,
    ROUND(SUM(days_late) / COUNT(days_late), 2) AS avg_days_late,
    SUM(item_value) AS item_value,
    SUM(freight_value) AS freight_value,
    ROUND(100 * SUM(freight_value) / NULLIF(SUM(item_value), 0), 1) AS freight_pct,
    CAST(SUM(reviews) AS SIGNED) AS reviews,
    ROUND(SUM(review_score_total) / NULLIF(SUM(reviews), 0), 2) AS avg_review_score
FROM {{warehouse}}.order_measures
GROUP BY customer_state;

-- One row per month of purchase: where the delivery time is spent. Covers
-- delivered orders with all four timestamps, counted in measured_orders.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_delivery_stages_by_month AS
SELECT
    calendar_month,
    COUNT(handling_seconds) AS measured_orders,
    ROUND(SUM(approval_seconds) / (86400 * COUNT(approval_seconds)), 2) AS avg_approval_days,
    ROUND(SUM(handling_seconds) / (86400 * COUNT(handling_seconds)), 2) AS avg_handling_days,
    ROUND(SUM(transit_seconds) / (86400 * COUNT(transit_seconds)), 2) AS avg_transit_days
FROM {{warehouse}}.order_measures
GROUP BY calendar_month;

-- One row per seller state and customer state. The inner query reduces the
-- items to one row per order and seller state, so an order counts once per
-- route however many items it has.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_by_route AS
SELECT
    i.seller_state,
    m.customer_state,
    COUNT(*) AS orders,
    COUNT(m.delivery_days) AS delivered_orders,
    COUNT(m.days_late) AS late_orders,
    ROUND(100 * (COUNT(m.delivery_days) - COUNT(m.days_late))
          / NULLIF(COUNT(m.delivery_days), 0), 1) AS on_time_pct,
    ROUND(SUM(m.delivery_days) / COUNT(m.delivery_days), 2) AS avg_delivery_days,
    ROUND(SUM(m.transit_seconds) / (86400 * COUNT(m.transit_seconds)), 2) AS avg_transit_days,
    CAST(SUM(i.items) AS SIGNED) AS items,
    SUM(i.item_value) AS item_value,
    SUM(i.freight_value) AS freight_value,
    ROUND(100 * SUM(i.freight_value) / NULLIF(SUM(i.item_value), 0), 1) AS freight_pct
FROM (
    SELECT
        COALESCE(s.state, 'unknown') AS seller_state,
        oi.order_key,
        COUNT(*) AS items,
        SUM(oi.price) AS item_value,
        SUM(oi.freight_value) AS freight_value
    FROM {{warehouse}}.fact_order_items AS oi
    JOIN {{warehouse}}.dim_seller AS s ON s.seller_key = oi.seller_key
    GROUP BY COALESCE(s.state, 'unknown'), oi.order_key
) AS i
JOIN {{warehouse}}.order_measures AS m ON m.order_key = i.order_key
GROUP BY i.seller_state, m.customer_state;

-- One row per seller. An order counts once for each of its sellers.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_by_seller AS
SELECT
    s.seller_id,
    COALESCE(s.state, 'unknown') AS seller_state,
    COUNT(*) AS orders,
    COUNT(m.delivery_days) AS delivered_orders,
    COUNT(m.days_late) AS late_orders,
    ROUND(100 * (COUNT(m.delivery_days) - COUNT(m.days_late))
          / NULLIF(COUNT(m.delivery_days), 0), 1) AS on_time_pct,
    ROUND(SUM(m.handling_seconds) / (86400 * COUNT(m.handling_seconds)), 2) AS avg_handling_days,
    CAST(SUM(i.items) AS SIGNED) AS items,
    SUM(i.item_value) AS item_value,
    SUM(i.freight_value) AS freight_value,
    ROUND(100 * SUM(i.freight_value) / NULLIF(SUM(i.item_value), 0), 1) AS freight_pct
FROM (
    SELECT
        seller_key,
        order_key,
        COUNT(*) AS items,
        SUM(price) AS item_value,
        SUM(freight_value) AS freight_value
    FROM {{warehouse}}.fact_order_items
    GROUP BY seller_key, order_key
) AS i
JOIN {{warehouse}}.order_measures AS m ON m.order_key = i.order_key
JOIN {{warehouse}}.dim_seller AS s ON s.seller_key = i.seller_key
GROUP BY s.seller_id, s.state;

-- One row per product category.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_by_category AS
SELECT
    p.category_name_english AS category,
    COUNT(DISTINCT oi.order_key) AS orders,
    COUNT(*) AS items,
    SUM(oi.price) AS item_value,
    SUM(oi.freight_value) AS freight_value,
    ROUND(100 * SUM(oi.freight_value) / NULLIF(SUM(oi.price), 0), 1) AS freight_pct,
    ROUND(SUM(p.weight_g) / COUNT(p.weight_g), 0) AS avg_item_weight_g
FROM {{warehouse}}.fact_order_items AS oi
JOIN {{warehouse}}.dim_product AS p ON p.product_key = oi.product_key
GROUP BY p.category_name_english;

-- One row per delivery result: do late orders get worse reviews?
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_by_delivery_result AS
SELECT
    delivery_result_order AS sort_order,
    delivery_result,
    COUNT(*) AS orders,
    CAST(SUM(reviews) AS SIGNED) AS reviews,
    ROUND(SUM(review_score_total) / NULLIF(SUM(reviews), 0), 2) AS avg_review_score
FROM {{warehouse}}.order_measures
GROUP BY delivery_result_order, delivery_result;

-- One row per payment type. An order can use several.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_by_payment_type AS
SELECT
    payment_type,
    COUNT(DISTINCT order_key) AS orders,
    COUNT(*) AS payments,
    SUM(payment_value) AS payment_value,
    ROUND(100 * SUM(payment_value) / NULLIF(SUM(SUM(payment_value)) OVER (), 0), 1)
        AS payment_value_pct,
    ROUND(SUM(payment_installments) / COUNT(*), 2) AS avg_installments
FROM {{warehouse}}.fact_payments
GROUP BY payment_type;

-- One row per order status.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.kpi_by_order_status AS
SELECT
    order_status,
    COUNT(*) AS orders,
    ROUND(100 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS orders_pct,
    SUM(item_value) AS item_value,
    SUM(freight_value) AS freight_value
FROM {{warehouse}}.order_measures
GROUP BY order_status;

-- One row per order. is_delivered = 1 marks the orders that delivered_orders
-- counts, and is_late = 1 those that late_orders counts.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.detail_orders AS
SELECT
    o.order_id,
    m.purchase_date,
    m.calendar_month,
    m.customer_state,
    m.order_status,
    m.delivery_result,
    o.is_delivered,
    o.is_late,
    m.delivery_days,
    m.delivery_vs_estimate_days,
    o.item_count AS items,
    m.item_value,
    m.freight_value,
    m.reviews,
    ROUND(m.review_score_total / NULLIF(m.reviews, 0), 2) AS avg_review_score
FROM {{warehouse}}.order_measures AS m
JOIN {{warehouse}}.fact_orders AS o ON o.order_key = m.order_key;

-- One row per item, with its order: the rows behind sellers, routes and categories.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.detail_items AS
SELECT
    o.order_id,
    i.order_item_id,
    m.purchase_date,
    m.calendar_month,
    m.customer_state,
    m.order_status,
    m.delivery_result,
    o.is_delivered,
    o.is_late,
    s.seller_id,
    COALESCE(s.state, 'unknown') AS seller_state,
    p.category_name_english AS category,
    i.price AS item_value,
    i.freight_value
FROM {{warehouse}}.fact_order_items AS i
JOIN {{warehouse}}.order_measures AS m ON m.order_key = i.order_key
JOIN {{warehouse}}.fact_orders AS o ON o.order_key = i.order_key
JOIN {{warehouse}}.dim_seller AS s ON s.seller_key = i.seller_key
JOIN {{warehouse}}.dim_product AS p ON p.product_key = i.product_key;

-- One row per payment, with its order: the rows behind the payment types.
CREATE OR REPLACE SQL SECURITY INVOKER VIEW {{warehouse}}.detail_payments AS
SELECT
    o.order_id,
    p.payment_sequential,
    m.purchase_date,
    m.calendar_month,
    m.customer_state,
    m.order_status,
    m.delivery_result,
    o.is_delivered,
    o.is_late,
    p.payment_type,
    p.payment_installments,
    p.payment_value
FROM {{warehouse}}.fact_payments AS p
JOIN {{warehouse}}.order_measures AS m ON m.order_key = p.order_key
JOIN {{warehouse}}.fact_orders AS o ON o.order_key = p.order_key;
