-- =====================================================================
-- Load warehouse dimensions from staging.
-- =====================================================================

-- Calendar spanning every date that any fact references.
SET SESSION cte_max_recursion_depth = 10000;

INSERT INTO {{warehouse}}.dim_date (
    date_key, full_date, year, quarter, month, month_name, calendar_month,
    day_of_month, day_of_week, day_name, iso_week, is_weekend
)
WITH RECURSIVE bounds AS (
    SELECT MIN(d) AS start_date, MAX(d) AS end_date
    FROM (
        SELECT DATE(order_purchase_timestamp) AS d FROM {{staging}}.orders
        UNION ALL SELECT DATE(order_approved_at) FROM {{staging}}.orders
        UNION ALL SELECT DATE(order_delivered_carrier_date) FROM {{staging}}.orders
        UNION ALL SELECT DATE(order_delivered_customer_date) FROM {{staging}}.orders
        UNION ALL SELECT order_estimated_delivery_date FROM {{staging}}.orders
        UNION ALL SELECT DATE(shipping_limit_date) FROM {{staging}}.order_items
        UNION ALL SELECT review_creation_date FROM {{staging}}.order_reviews
        UNION ALL SELECT DATE(review_answer_timestamp) FROM {{staging}}.order_reviews
    ) AS all_dates
),
calendar (d) AS (
    SELECT start_date FROM bounds
    UNION ALL
    SELECT calendar.d + INTERVAL 1 DAY
    FROM calendar JOIN bounds ON calendar.d < bounds.end_date
)
SELECT
    CAST(DATE_FORMAT(d, '%Y%m%d') AS UNSIGNED),
    d,
    YEAR(d),
    QUARTER(d),
    MONTH(d),
    MONTHNAME(d),
    DATE_FORMAT(d, '%Y-%m'),
    DAYOFMONTH(d),
    WEEKDAY(d) + 1,
    DAYNAME(d),
    WEEK(d, 3),
    WEEKDAY(d) >= 5
FROM calendar;

INSERT INTO {{warehouse}}.dim_customer (
    customer_id, customer_unique_id, zip_code_prefix, city, state, latitude, longitude
)
SELECT
    c.customer_id,
    c.customer_unique_id,
    c.customer_zip_code_prefix,
    c.customer_city,
    c.customer_state,
    z.latitude,
    z.longitude
FROM {{staging}}.customers AS c
LEFT JOIN {{staging}}.zip_code_locations AS z
    ON z.zip_code_prefix = c.customer_zip_code_prefix
ORDER BY c.customer_id;

INSERT INTO {{warehouse}}.dim_seller (
    seller_id, zip_code_prefix, city, state, latitude, longitude
)
SELECT
    s.seller_id,
    s.seller_zip_code_prefix,
    s.seller_city,
    s.seller_state,
    z.latitude,
    z.longitude
FROM {{staging}}.sellers AS s
LEFT JOIN {{staging}}.zip_code_locations AS z
    ON z.zip_code_prefix = s.seller_zip_code_prefix
ORDER BY s.seller_id;

INSERT INTO {{warehouse}}.dim_product (
    product_id, category_name, category_name_english, name_length, description_length,
    photos_qty, weight_g, length_cm, height_cm, width_cm, volume_cm3
)
SELECT
    p.product_id,
    COALESCE(p.product_category_name, 'unknown'),
    COALESCE(p.product_category_name_english, 'unknown'),
    p.product_name_length,
    p.product_description_length,
    p.product_photos_qty,
    p.product_weight_g,
    p.product_length_cm,
    p.product_height_cm,
    p.product_width_cm,
    p.product_length_cm * p.product_height_cm * p.product_width_cm
FROM {{staging}}.products AS p
ORDER BY p.product_id;
