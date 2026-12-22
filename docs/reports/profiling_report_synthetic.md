# Dataset profiling report

**Dataset:** SYNTHETIC sample data (not real Olist data)

> ⚠️ Profile of the **synthetic** sample. It describes randomly generated test data, not the real Olist business.

## Files

| File | Rows | Cols | Size (bytes) | BOM | Line endings | Multi-line records | Rejected | Exact duplicate rows |
|---|---:|---:|---:|---|---|---:|---:|---:|
| `product_category_name_translation.csv` | 12 | 2 | 404 | yes | CRLF | 0 | 0 | 0 |
| `olist_geolocation_dataset.csv` | 86 | 5 | 5,142 | no | LF | 0 | 0 | 9 |
| `olist_customers_dataset.csv` | 400 | 5 | 35,472 | no | LF | 0 | 0 | 0 |
| `olist_sellers_dataset.csv` | 25 | 4 | 1,449 | no | LF | 0 | 0 | 0 |
| `olist_products_dataset.csv` | 80 | 9 | 5,948 | no | LF | 0 | 0 | 0 |
| `olist_orders_dataset.csv` | 400 | 8 | 69,541 | no | LF | 0 | 0 | 0 |
| `olist_order_items_dataset.csv` | 467 | 7 | 64,022 | no | LF | 0 | 0 | 0 |
| `olist_order_payments_dataset.csv` | 427 | 5 | 24,011 | no | LF | 0 | 0 | 0 |
| `olist_order_reviews_dataset.csv` | 397 | 7 | 51,394 | no | mixed | 26 | 0 | 0 |

## Keys

| Table | Primary key | Duplicate keys | Blank key values | Single-column key candidates |
|---|---|---:|---:|---|
| category_translation | `product_category_name` | 0 | 0 | `product_category_name`, `product_category_name_english` |
| geolocation | none | - | - | none |
| customers | `customer_id` | 0 | 0 | `customer_id` |
| sellers | `seller_id` | 0 | 0 | `seller_id` |
| products | `product_id` | 0 | 0 | `product_id` |
| orders | `order_id` | 0 | 0 | `order_id`, `customer_id`, `order_purchase_timestamp` |
| order_items | `order_id, order_item_id` | 0 | 0 | none |
| order_payments | `order_id, payment_sequential` | 0 | 0 | `payment_value` |
| order_reviews | `review_id, order_id` | 0 | 0 | `review_answer_timestamp` |

## Relationships

| Child | Parent | Enforced | Rows with key | Orphan rows | Max children per parent | Cardinality |
|---|---|---|---:|---:|---:|---|
| `customers.customer_zip_code_prefix` | `geolocation.geolocation_zip_code_prefix` | no (soft) | 400 | 100 | 16 | one-to-many |
| `sellers.seller_zip_code_prefix` | `geolocation.geolocation_zip_code_prefix` | no (soft) | 25 | 11 | 3 | one-to-many |
| `products.product_category_name` | `category_translation.product_category_name` | no (soft) | 77 | 2 | 12 | one-to-many |
| `orders.customer_id` | `customers.customer_id` | yes | 400 | 0 | 1 | one-to-one (observed) |
| `order_items.order_id` | `orders.order_id` | yes | 467 | 0 | 3 | one-to-many |
| `order_items.product_id` | `products.product_id` | yes | 467 | 0 | 14 | one-to-many |
| `order_items.seller_id` | `sellers.seller_id` | yes | 467 | 0 | 30 | one-to-many |
| `order_payments.order_id` | `orders.order_id` | yes | 427 | 0 | 2 | one-to-many |
| `order_reviews.order_id` | `orders.order_id` | yes | 397 | 0 | 2 | one-to-many |

## category_translation (`product_category_name_translation.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `product_category_name` | string | text | 0 | 0 | 12 | 9 to 22 | 0 | 0 | top: automotivo (1), beleza_saude (1), brinquedos (1), cama_mesa_banho (1), esporte_lazer (1) |
| `product_category_name_english` | string | text | 0 | 0 | 12 | 4 to 21 | 0 | 0 | top: auto (1), bed_bath_table (1), computers_accessories (1), furniture_decor (1), garden_tools (1) |

## geolocation (`olist_geolocation_dataset.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `geolocation_zip_code_prefix` | zip_prefix | zip5 | 0 | 0 | 36 | 5 to 5 | 0 | 0 |  |
| `geolocation_lat` | float | decimal | 0 | 0 | 77 | 17 to 18 | 0 | 0 | min -30.1423 / median -22.7946 / max -3.6647, mean -19.9632 |
| `geolocation_lng` | float | decimal | 0 | 0 | 77 | 18 to 18 | 0 | 0 | min -51.3464 / median -46.8335 / max -34.8636, mean -45.1734 |
| `geolocation_city` | string | text | 0 | 0 | 12 | 6 to 14 | 0 | 0 | top: salvador (13), porto alegre (10), sao paulo (9), brasilia (8), campinas (8) |
| `geolocation_state` | state | text | 0 | 0 | 11 | 2 to 2 | 0 | 0 | 86 with upper case; top: SP (17), BA (13), RS (10), DF (8), MG (7) |

## customers (`olist_customers_dataset.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `customer_id` | id | hex32 | 0 | 0 | 400 | 32 to 32 | 0 | 0 |  |
| `customer_unique_id` | id | hex32 | 0 | 0 | 340 | 32 to 32 | 0 | 0 |  |
| `customer_zip_code_prefix` | zip_prefix | zip5 | 0 | 0 | 47 | 5 to 5 | 0 | 0 |  |
| `customer_city` | string | text | 0 | 0 | 12 | 6 to 14 | 0 | 0 | top: brasilia (42), fortaleza (41), goiania (41), curitiba (39), rio de janeiro (38) |
| `customer_state` | state | text | 0 | 0 | 11 | 2 to 2 | 0 | 0 | 400 with upper case; top: SP (58), DF (42), CE (41), GO (41), PR (39) |

## sellers (`olist_sellers_dataset.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `seller_id` | id | hex32 | 0 | 0 | 25 | 32 to 32 | 0 | 0 |  |
| `seller_zip_code_prefix` | zip_prefix | zip5 | 0 | 0 | 21 | 5 to 5 | 0 | 0 | top: 30476 (3), 09024 (2), 22418 (2), 04648 (1), 13057 (1) |
| `seller_city` | string | text | 0 | 0 | 12 | 6 to 14 | 0 | 0 | top: belo horizonte (4), rio de janeiro (4), florianopolis (3), fortaleza (3), sao paulo (3) |
| `seller_state` | state | text | 0 | 0 | 11 | 2 to 2 | 0 | 0 | 25 with upper case; top: MG (4), RJ (4), SP (4), CE (3), SC (3) |

## products (`olist_products_dataset.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `product_id` | id | hex32 | 0 | 0 | 80 | 32 to 32 | 0 | 0 |  |
| `product_category_name` | string | text | 3 | 3.75 | 13 | 8 to 22 | 0 | 0 | top: telefonia (12), perfumaria (10), esporte_lazer (9), ferramentas_jardim (9), automotivo (6) |
| `product_name_lenght` | integer | integer | 3 | 3.75 | 44 | 2 to 2 | 0 | 0 | min 11 / median 45 / max 76, mean 44.4026 |
| `product_description_lenght` | integer | integer | 3 | 3.75 | 77 | 2 to 4 | 0 | 0 | min 70 / median 1,803 / max 3,499, mean 1,808.0519 |
| `product_photos_qty` | integer | integer | 3 | 3.75 | 8 | 1 to 1 | 0 | 0 | min 1 / median 4 / max 8, mean 4.4675; top: 7 (12), 1 (11), 3 (11), 8 (11), 5 (10) |
| `product_weight_g` | integer | integer | 2 | 2.5 | 78 | 3 to 5 | 0 | 0 | min 768 / median 15,697 / max 29,819, mean 15,685.5641 |
| `product_length_cm` | integer | integer | 2 | 2.5 | 57 | 1 to 3 | 0 | 0 | min 7 / median 66 / max 104, mean 61.3077 |
| `product_height_cm` | integer | integer | 2 | 2.5 | 59 | 1 to 3 | 0 | 0 | min 2 / median 51.5 / max 105, mean 52.5385 |
| `product_width_cm` | integer | integer | 2 | 2.5 | 58 | 1 to 3 | 0 | 0 | min 9 / median 64 / max 117, mean 64.3205 |

## orders (`olist_orders_dataset.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `order_id` | id | hex32 | 0 | 0 | 400 | 32 to 32 | 0 | 0 |  |
| `customer_id` | id | hex32 | 0 | 0 | 400 | 32 to 32 | 0 | 0 |  |
| `order_status` | string | text | 0 | 0 | 8 | 7 to 11 | 0 | 0 | 0 unexpected values; top: delivered (354), shipped (13), unavailable (9), canceled (8), created (6) |
| `order_purchase_timestamp` | datetime | datetime | 0 | 0 | 400 | 19 to 19 | 0 | 0 | 2017-01-03 16:44:48 → 2018-08-22 02:46:20 |
| `order_approved_at` | datetime | datetime | 13 | 3.25 | 387 | 19 to 19 | 0 | 0 | 2017-01-05 05:04:03 → 2018-08-23 12:36:05 |
| `order_delivered_carrier_date` | datetime | datetime | 33 | 8.25 | 367 | 19 to 19 | 0 | 0 | 2017-01-10 03:34:51 → 2018-08-27 09:15:58 |
| `order_delivered_customer_date` | datetime | datetime | 51 | 12.75 | 349 | 19 to 19 | 0 | 0 | 2017-01-22 07:09:11 → 2018-09-21 03:50:02 |
| `order_estimated_delivery_date` | datetime | datetime | 0 | 0 | 281 | 19 to 19 | 0 | 0 | 2017-01-22 00:00:00 → 2018-09-24 00:00:00 (midnight only) |

## order_items (`olist_order_items_dataset.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `order_id` | id | hex32 | 0 | 0 | 385 | 32 to 32 | 0 | 0 |  |
| `order_item_id` | integer | integer | 0 | 0 | 3 | 1 to 1 | 0 | 0 | min 1 / median 1 / max 3, mean 1.2034; top: 1 (385), 2 (69), 3 (13) |
| `product_id` | id | hex32 | 0 | 0 | 80 | 32 to 32 | 0 | 0 |  |
| `seller_id` | id | hex32 | 0 | 0 | 25 | 32 to 32 | 0 | 0 |  |
| `shipping_limit_date` | datetime | datetime | 0 | 0 | 385 | 19 to 19 | 0 | 0 | 2017-01-11 18:04:52 → 2018-08-30 03:24:37 |
| `price` | decimal | decimal | 0 | 0 | 464 | 5 to 7 | 0 | 0 | min 10.12 / median 773.41 / max 1,491.99, mean 758.2831 |
| `freight_value` | decimal | decimal | 0 | 0 | 445 | 4 to 5 | 0 | 0 | min 0.3 / median 29.61 / max 59.96, mean 29.4272 |

## order_payments (`olist_order_payments_dataset.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `order_id` | id | hex32 | 0 | 0 | 400 | 32 to 32 | 0 | 0 |  |
| `payment_sequential` | integer | integer | 0 | 0 | 2 | 1 to 1 | 0 | 0 | min 1 / median 1 / max 2, mean 1.0632; top: 1 (400), 2 (27) |
| `payment_type` | string | text | 0 | 0 | 5 | 6 to 11 | 0 | 0 | 0 unexpected values; top: credit_card (290), boleto (76), voucher (51), debit_card (9), not_defined (1) |
| `payment_installments` | integer | integer | 0 | 0 | 10 | 1 to 2 | 0 | 0 | min 1 / median 3 / max 10, mean 3.9789; top: 1 (171), 7 (37), 2 (33), 3 (33), 10 (28) |
| `payment_value` | decimal | decimal | 0 | 0 | 427 | 4 to 7 | 0 | 0 | min 0 / median 858.56 / max 3,065.6, mean 862.9824 |

## order_reviews (`olist_order_reviews_dataset.csv`)

| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | Whitespace | Invalid for type | Notes |
|---|---|---|---:|---:|---:|---|---:|---:|---|
| `review_id` | id | hex32 | 0 | 0 | 396 | 32 to 32 | 0 | 0 |  |
| `order_id` | id | hex32 | 0 | 0 | 392 | 32 to 32 | 0 | 0 |  |
| `review_score` | integer | integer | 0 | 0 | 5 | 1 to 1 | 0 | 0 | min 1 / median 3 / max 5, mean 3.0756; top: 2 (85), 3 (83), 4 (83), 5 (81), 1 (65) |
| `review_comment_title` | text | text | 352 | 88.665 | 6 | 5 to 15 | 0 | 0 | top: Não recebi (11), Entrega rápida (8), Ótimo (8), Bom, mas "caro" (7), Produto ok (7) |
| `review_comment_message` | text | text | 223 | 56.1713 | 7 | 3 to 47 | 0 | 0 | 26 with line breaks; top: Prazo de entrega não cumprido. (28), Texto sintético, com vírgula, para testar CSV. (27), Disse "excelente" na embalagem. (26), Linha um do comentário
linha dois do comentário (26), Ok. (25) |
| `review_creation_date` | datetime | datetime | 0 | 0 | 292 | 19 to 19 | 0 | 0 | 2017-01-23 00:00:00 → 2018-09-25 00:00:00 (midnight only) |
| `review_answer_timestamp` | datetime | datetime | 0 | 0 | 397 | 19 to 19 | 0 | 0 | 2017-01-27 18:50:42 → 2018-09-27 15:25:59 |
