-- =====================================================================
-- Load warehouse facts from staging.
--
-- Fan-out protection: order-level totals are aggregated per order in
-- separate derived tables (items, payments, reviews) BEFORE joining to the
-- order. Joining the raw one-to-many tables directly would multiply item
-- prices by the number of payments/reviews.
-- =====================================================================

INSERT INTO {{warehouse}}.fact_orders (
    order_id, customer_key, order_status,
    purchase_date_key, approved_date_key, delivered_carrier_date_key,
    delivered_customer_date_key, estimated_delivery_date_key,
    purchase_ts, approved_ts, delivered_carrier_ts, delivered_customer_ts,
    estimated_delivery_date,
    item_count, seller_count, items_price_total, freight_total,
    payment_count, payment_total, review_count, review_score_avg,
    is_delivered, delivery_days, delivery_vs_estimate_days, is_late
)
SELECT
    o.order_id,
    dc.customer_key,
    o.order_status,
    CAST(DATE_FORMAT(o.order_purchase_timestamp, '%Y%m%d') AS UNSIGNED),
    CAST(DATE_FORMAT(o.order_approved_at, '%Y%m%d') AS UNSIGNED),
    CAST(DATE_FORMAT(o.order_delivered_carrier_date, '%Y%m%d') AS UNSIGNED),
    CAST(DATE_FORMAT(o.order_delivered_customer_date, '%Y%m%d') AS UNSIGNED),
    CAST(DATE_FORMAT(o.order_estimated_delivery_date, '%Y%m%d') AS UNSIGNED),
    o.order_purchase_timestamp,
    o.order_approved_at,
    o.order_delivered_carrier_date,
    o.order_delivered_customer_date,
    o.order_estimated_delivery_date,
    COALESCE(i.item_count, 0),
    COALESCE(i.seller_count, 0),
    COALESCE(i.price_total, 0),
    COALESCE(i.freight_total, 0),
    COALESCE(p.payment_count, 0),
    COALESCE(p.payment_total, 0),
    COALESCE(r.review_count, 0),
    r.score_avg,
    (o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL),
    CASE WHEN o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL
         THEN ROUND(TIMESTAMPDIFF(SECOND, o.order_purchase_timestamp,
                                  o.order_delivered_customer_date) / 86400, 2) END,
    CASE WHEN o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL
         THEN DATEDIFF(DATE(o.order_delivered_customer_date), o.order_estimated_delivery_date) END,
    CASE WHEN o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL
         THEN DATE(o.order_delivered_customer_date) > o.order_estimated_delivery_date END
FROM {{staging}}.orders AS o
JOIN {{warehouse}}.dim_customer AS dc ON dc.customer_id = o.customer_id
LEFT JOIN (
    SELECT order_id,
           COUNT(*) AS item_count,
           COUNT(DISTINCT seller_id) AS seller_count,
           SUM(price) AS price_total,
           SUM(freight_value) AS freight_total
    FROM {{staging}}.order_items
    GROUP BY order_id
) AS i ON i.order_id = o.order_id
LEFT JOIN (
    SELECT order_id, COUNT(*) AS payment_count, SUM(payment_value) AS payment_total
    FROM {{staging}}.order_payments
    GROUP BY order_id
) AS p ON p.order_id = o.order_id
LEFT JOIN (
    SELECT order_id, COUNT(*) AS review_count, ROUND(AVG(review_score), 2) AS score_avg
    FROM {{staging}}.order_reviews
    GROUP BY order_id
) AS r ON r.order_id = o.order_id
ORDER BY o.order_purchase_timestamp, o.order_id;

INSERT INTO {{warehouse}}.fact_order_items (
    order_key, order_item_id, order_id, product_key, seller_key, customer_key,
    purchase_date_key, shipping_limit_ts, price, freight_value
)
SELECT
    fo.order_key,
    oi.order_item_id,
    oi.order_id,
    dp.product_key,
    ds.seller_key,
    fo.customer_key,
    fo.purchase_date_key,
    oi.shipping_limit_date,
    oi.price,
    oi.freight_value
FROM {{staging}}.order_items AS oi
JOIN {{warehouse}}.fact_orders AS fo ON fo.order_id = oi.order_id
JOIN {{warehouse}}.dim_product AS dp ON dp.product_id = oi.product_id
JOIN {{warehouse}}.dim_seller AS ds ON ds.seller_id = oi.seller_id;

INSERT INTO {{warehouse}}.fact_payments (
    order_key, payment_sequential, order_id, customer_key, purchase_date_key,
    payment_type, payment_installments, payment_value
)
SELECT
    fo.order_key,
    op.payment_sequential,
    op.order_id,
    fo.customer_key,
    fo.purchase_date_key,
    op.payment_type,
    op.payment_installments,
    op.payment_value
FROM {{staging}}.order_payments AS op
JOIN {{warehouse}}.fact_orders AS fo ON fo.order_id = op.order_id;

INSERT INTO {{warehouse}}.fact_reviews (
    review_id, order_key, order_id, customer_key, review_score, has_title, has_comment,
    creation_date_key, answer_ts, response_hours
)
SELECT
    rv.review_id,
    fo.order_key,
    rv.order_id,
    fo.customer_key,
    rv.review_score,
    rv.review_comment_title IS NOT NULL,
    rv.review_comment_message IS NOT NULL,
    CAST(DATE_FORMAT(rv.review_creation_date, '%Y%m%d') AS UNSIGNED),
    rv.review_answer_timestamp,
    ROUND(TIMESTAMPDIFF(SECOND, rv.review_creation_date, rv.review_answer_timestamp) / 3600, 2)
FROM {{staging}}.order_reviews AS rv
JOIN {{warehouse}}.fact_orders AS fo ON fo.order_id = rv.order_id;
