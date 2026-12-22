# Data quality report

**Dataset:** SYNTHETIC sample data (not real Olist data)

> ⚠️ This report was produced from the **synthetic** sample. The counts describe randomly generated test data and say nothing about the real Olist business.

## Summary

| Total checks | Passed | Failed | Warnings |
|---:|---:|---:|---:|
| 156 | 150 | 0 | 6 |

## Affected tables

| Layer | Table | Checks | Failed | Warnings | Violating records |
|---|---|---:|---:|---:|---:|
| raw | category_translation | 3 | 0 | 0 | 0 |
| raw | geolocation | 3 | 0 | 1 | 9 |
| raw | customers | 3 | 0 | 0 | 0 |
| raw | sellers | 3 | 0 | 0 | 0 |
| raw | products | 3 | 0 | 0 | 0 |
| raw | orders | 3 | 0 | 0 | 0 |
| raw | order_items | 3 | 0 | 0 | 0 |
| raw | order_payments | 3 | 0 | 0 | 0 |
| raw | order_reviews | 3 | 0 | 0 | 0 |
| staging | category_translation | 5 | 0 | 0 | 0 |
| staging | geolocation | 5 | 0 | 0 | 0 |
| staging | customers | 7 | 0 | 1 | 100 |
| staging | sellers | 6 | 0 | 1 | 11 |
| staging | products | 6 | 0 | 0 | 0 |
| staging | orders | 21 | 0 | 2 | 16 |
| staging | order_items | 16 | 0 | 0 | 0 |
| staging | order_payments | 12 | 0 | 0 | 0 |
| staging | order_reviews | 11 | 0 | 0 | 0 |
| staging | zip_code_locations | 1 | 0 | 0 | 0 |
| staging | quarantine | 1 | 0 | 0 | 0 |
| staging | record_issues | 11 | 0 | 0 | 0 |
| staging | duplicate_groups | 10 | 0 | 0 | 0 |
| warehouse | dim_customer | 2 | 0 | 1 | 100 |
| warehouse | dim_seller | 1 | 0 | 0 | 0 |
| warehouse | dim_product | 1 | 0 | 0 | 0 |
| warehouse | fact_orders | 6 | 0 | 0 | 0 |
| warehouse | fact_order_items | 3 | 0 | 0 | 0 |
| warehouse | fact_payments | 2 | 0 | 0 | 0 |
| warehouse | fact_reviews | 2 | 0 | 0 | 0 |

## Failed checks and warnings

| Status | Check | Description | Violations | Examples |
|---|---|---|---:|---|
| WARNING | `raw.geolocation.exact_duplicates` | rows of geolocation that exactly duplicate an earlier row (all source columns) | 9 | - |
| WARNING | `staging.customers.customer_zip_code_prefix.fk.zip_code_locations` | customers.(customer_zip_code_prefix) must exist in zip_code_locations | 100 | `10012`<br>`13139`<br>`22418`<br>`30476`<br>`42413` |
| WARNING | `staging.orders.payment_vs_items_total` | orders whose payments differ from items + freight by more than 0.01 | 1 | - |
| WARNING | `staging.orders.without_items` | orders with no items (e.g. canceled/unavailable orders) | 15 | `04ffeab2cb7b0b3a8b2d158acd5ae324`<br>`0a3731ab0be3534ae1ad640c7463835e`<br>`0f037337b9f6143bb238305621ec4754`<br>`37f25d368bddcee370fd6672b80f16c5`<br>`3b504fda7875b1c777243aa3c438eae0` |
| WARNING | `staging.sellers.seller_zip_code_prefix.fk.zip_code_locations` | sellers.(seller_zip_code_prefix) must exist in zip_code_locations | 11 | `22418`<br>`30476`<br>`51556`<br>`61236`<br>`71731` |
| WARNING | `warehouse.dim_customer.missing_coordinates` | customers whose zip prefix has no known coordinates | 100 | `000cd21a65a7ba30f5b70dd9728f5897`<br>`02141a68952d986c16db8a18fd8398c3`<br>`058e389e509d97cddb107e7f36fea0b4`<br>`0b7d185670c2360025545c1a9f88dda3`<br>`0e165b129bdc70d19cbf7b8c74102d5d` |

## Cleaning audit (latest staging run)

| Table | Rule | Rows / values affected |
|---|---|---:|
| category_translation | `CATEGORY_TRANSLATION_SUPPLEMENTED` | 1 |
| geolocation | `EXACT_DUPLICATE_REMOVED` | 9 |
| order_payments | `PAYMENT_TYPE_NOT_DEFINED` | 1 |
| order_payments | `PAYMENT_ZERO_VALUE` | 1 |
| order_reviews | `BLANK_TO_NULL` | 575 |
| orders | `BLANK_TO_NULL` | 97 |
| orders | `ORDER_STATUS_DATE_MISMATCH` | 5 |
| products | `BLANK_TO_NULL` | 20 |
| products | `PRODUCT_CATEGORY_MISSING` | 3 |
| products | `PRODUCT_DIMENSIONS_MISSING` | 2 |

## Flagged records (kept in staging)

| Table | Rule | Severity | Records |
|---|---|---|---:|
| category_translation | `CATEGORY_TRANSLATION_SUPPLEMENTED` | info | 1 |
| order_payments | `PAYMENT_TYPE_NOT_DEFINED` | warning | 1 |
| order_payments | `PAYMENT_ZERO_VALUE` | info | 1 |
| orders | `ORDER_STATUS_DATE_MISMATCH` | warning | 5 |
| products | `PRODUCT_CATEGORY_MISSING` | info | 3 |
| products | `PRODUCT_DIMENSIONS_MISSING` | info | 2 |

## Quarantined records

None.

## All checks

| Status | Check | Severity | Violations |
|---|---|---|---:|
| passed | `raw.category_translation.row_count_vs_load_log` | error | 0 |
| passed | `raw.category_translation.rejected_records` | warning | 0 |
| passed | `raw.category_translation.exact_duplicates` | warning | 0 |
| passed | `raw.geolocation.row_count_vs_load_log` | error | 0 |
| passed | `raw.geolocation.rejected_records` | warning | 0 |
| warning | `raw.geolocation.exact_duplicates` | warning | 9 |
| passed | `raw.customers.row_count_vs_load_log` | error | 0 |
| passed | `raw.customers.rejected_records` | warning | 0 |
| passed | `raw.customers.exact_duplicates` | warning | 0 |
| passed | `raw.sellers.row_count_vs_load_log` | error | 0 |
| passed | `raw.sellers.rejected_records` | warning | 0 |
| passed | `raw.sellers.exact_duplicates` | warning | 0 |
| passed | `raw.products.row_count_vs_load_log` | error | 0 |
| passed | `raw.products.rejected_records` | warning | 0 |
| passed | `raw.products.exact_duplicates` | warning | 0 |
| passed | `raw.orders.row_count_vs_load_log` | error | 0 |
| passed | `raw.orders.rejected_records` | warning | 0 |
| passed | `raw.orders.exact_duplicates` | warning | 0 |
| passed | `raw.order_items.row_count_vs_load_log` | error | 0 |
| passed | `raw.order_items.rejected_records` | warning | 0 |
| passed | `raw.order_items.exact_duplicates` | warning | 0 |
| passed | `raw.order_payments.row_count_vs_load_log` | error | 0 |
| passed | `raw.order_payments.rejected_records` | warning | 0 |
| passed | `raw.order_payments.exact_duplicates` | warning | 0 |
| passed | `raw.order_reviews.row_count_vs_load_log` | error | 0 |
| passed | `raw.order_reviews.rejected_records` | warning | 0 |
| passed | `raw.order_reviews.exact_duplicates` | warning | 0 |
| passed | `staging.category_translation.product_category_name.not_null` | error | 0 |
| passed | `staging.category_translation.product_category_name_english.not_null` | error | 0 |
| passed | `staging.category_translation.product_category_name.unique` | error | 0 |
| passed | `staging.geolocation.geolocation_lat.not_null` | error | 0 |
| passed | `staging.geolocation.geolocation_lng.not_null` | error | 0 |
| passed | `staging.geolocation.geolocation_zip_code_prefix.not_null` | error | 0 |
| passed | `staging.customers.customer_id.not_null` | error | 0 |
| passed | `staging.customers.customer_unique_id.not_null` | error | 0 |
| passed | `staging.customers.customer_id.unique` | error | 0 |
| passed | `staging.sellers.seller_id.not_null` | error | 0 |
| passed | `staging.sellers.seller_id.unique` | error | 0 |
| passed | `staging.products.product_id.not_null` | error | 0 |
| passed | `staging.products.product_id.unique` | error | 0 |
| passed | `staging.orders.customer_id.not_null` | error | 0 |
| passed | `staging.orders.order_estimated_delivery_date.not_null` | error | 0 |
| passed | `staging.orders.order_id.not_null` | error | 0 |
| passed | `staging.orders.order_purchase_timestamp.not_null` | error | 0 |
| passed | `staging.orders.order_status.not_null` | error | 0 |
| passed | `staging.orders.order_id.unique` | error | 0 |
| passed | `staging.order_items.freight_value.not_null` | error | 0 |
| passed | `staging.order_items.order_id.not_null` | error | 0 |
| passed | `staging.order_items.order_item_id.not_null` | error | 0 |
| passed | `staging.order_items.price.not_null` | error | 0 |
| passed | `staging.order_items.product_id.not_null` | error | 0 |
| passed | `staging.order_items.seller_id.not_null` | error | 0 |
| passed | `staging.order_items.shipping_limit_date.not_null` | error | 0 |
| passed | `staging.order_items.order_id+order_item_id.unique` | error | 0 |
| passed | `staging.order_payments.order_id.not_null` | error | 0 |
| passed | `staging.order_payments.payment_installments.not_null` | error | 0 |
| passed | `staging.order_payments.payment_sequential.not_null` | error | 0 |
| passed | `staging.order_payments.payment_type.not_null` | error | 0 |
| passed | `staging.order_payments.payment_value.not_null` | error | 0 |
| passed | `staging.order_payments.order_id+payment_sequential.unique` | error | 0 |
| passed | `staging.order_reviews.order_id.not_null` | error | 0 |
| passed | `staging.order_reviews.review_answer_timestamp.not_null` | error | 0 |
| passed | `staging.order_reviews.review_creation_date.not_null` | error | 0 |
| passed | `staging.order_reviews.review_id.not_null` | error | 0 |
| passed | `staging.order_reviews.review_score.not_null` | error | 0 |
| passed | `staging.order_reviews.review_id+order_id.unique` | error | 0 |
| passed | `staging.zip_code_locations.zip_code_prefix.unique` | error | 0 |
| passed | `staging.orders.customer_id.fk.customers` | error | 0 |
| passed | `staging.order_items.order_id.fk.orders` | error | 0 |
| passed | `staging.order_items.product_id.fk.products` | error | 0 |
| passed | `staging.order_items.seller_id.fk.sellers` | error | 0 |
| passed | `staging.order_payments.order_id.fk.orders` | error | 0 |
| passed | `staging.order_reviews.order_id.fk.orders` | error | 0 |
| warning | `staging.customers.customer_zip_code_prefix.fk.zip_code_locations` | warning | 100 |
| warning | `staging.sellers.seller_zip_code_prefix.fk.zip_code_locations` | warning | 11 |
| passed | `staging.products.product_category_name.fk.category_translation` | error | 0 |
| passed | `staging.orders.order_status.accepted_values` | error | 0 |
| passed | `staging.order_payments.payment_type.accepted_values` | error | 0 |
| passed | `staging.customers.customer_state.accepted_values` | error | 0 |
| passed | `staging.sellers.seller_state.accepted_values` | error | 0 |
| passed | `staging.order_reviews.review_score.range` | error | 0 |
| passed | `staging.order_items.price.range` | error | 0 |
| passed | `staging.order_items.freight_value.range` | error | 0 |
| passed | `staging.order_payments.payment_value.range` | error | 0 |
| passed | `staging.order_payments.payment_installments.range` | warning | 0 |
| passed | `staging.products.product_weight_g.range` | warning | 0 |
| passed | `staging.orders.order_purchase_timestamp.date_range` | warning | 0 |
| passed | `staging.orders.order_estimated_delivery_date.date_range` | warning | 0 |
| passed | `staging.order_items.shipping_limit_date.date_range` | warning | 0 |
| passed | `staging.order_reviews.review_answer_timestamp.date_range` | warning | 0 |
| passed | `staging.orders.order_purchase_timestamp<=order_approved_at` | warning | 0 |
| passed | `staging.orders.order_purchase_timestamp<=order_delivered_carrier_date` | warning | 0 |
| passed | `staging.orders.order_approved_at<=order_delivered_carrier_date` | warning | 0 |
| passed | `staging.orders.order_delivered_carrier_date<=order_delivered_customer_date` | warning | 0 |
| passed | `staging.orders.order_purchase_timestamp<=order_delivered_customer_date` | warning | 0 |
| passed | `staging.orders.customer_id.unique` | warning | 0 |
| warning | `staging.orders.without_items` | warning | 15 |
| passed | `staging.orders.without_payments` | warning | 0 |
| warning | `staging.orders.payment_vs_items_total` | warning | 1 |
| passed | `staging.quarantine.records` | warning | 0 |
| passed | `staging.category_translation.reconcile_raw` | error | 0 |
| passed | `staging.category_translation.reconcile_table` | error | 0 |
| passed | `staging.category_translation.issues_traceable` | error | 0 |
| passed | `staging.category_translation.duplicate_groups_consistent` | error | 0 |
| passed | `staging.geolocation.reconcile_raw` | error | 0 |
| passed | `staging.geolocation.reconcile_table` | error | 0 |
| passed | `staging.geolocation.issues_traceable` | error | 0 |
| passed | `staging.geolocation.duplicate_groups_consistent` | error | 0 |
| passed | `staging.customers.reconcile_raw` | error | 0 |
| passed | `staging.customers.reconcile_table` | error | 0 |
| passed | `staging.customers.issues_traceable` | error | 0 |
| passed | `staging.customers.duplicate_groups_consistent` | error | 0 |
| passed | `staging.sellers.reconcile_raw` | error | 0 |
| passed | `staging.sellers.reconcile_table` | error | 0 |
| passed | `staging.sellers.issues_traceable` | error | 0 |
| passed | `staging.sellers.duplicate_groups_consistent` | error | 0 |
| passed | `staging.products.reconcile_raw` | error | 0 |
| passed | `staging.products.reconcile_table` | error | 0 |
| passed | `staging.products.issues_traceable` | error | 0 |
| passed | `staging.products.duplicate_groups_consistent` | error | 0 |
| passed | `staging.orders.reconcile_raw` | error | 0 |
| passed | `staging.orders.reconcile_table` | error | 0 |
| passed | `staging.orders.issues_traceable` | error | 0 |
| passed | `staging.orders.duplicate_groups_consistent` | error | 0 |
| passed | `staging.order_items.reconcile_raw` | error | 0 |
| passed | `staging.order_items.reconcile_table` | error | 0 |
| passed | `staging.order_items.issues_traceable` | error | 0 |
| passed | `staging.order_items.duplicate_groups_consistent` | error | 0 |
| passed | `staging.order_payments.reconcile_raw` | error | 0 |
| passed | `staging.order_payments.reconcile_table` | error | 0 |
| passed | `staging.order_payments.issues_traceable` | error | 0 |
| passed | `staging.order_payments.duplicate_groups_consistent` | error | 0 |
| passed | `staging.order_reviews.reconcile_raw` | error | 0 |
| passed | `staging.order_reviews.reconcile_table` | error | 0 |
| passed | `staging.order_reviews.issues_traceable` | error | 0 |
| passed | `staging.order_reviews.duplicate_groups_consistent` | error | 0 |
| passed | `staging.record_issues.load_matches_run` | error | 0 |
| passed | `staging.duplicate_groups.match_removed_counts` | error | 0 |
| passed | `staging.record_issues.pipeline_rows_documented` | error | 0 |
| passed | `warehouse.dim_customer.row_count_vs_staging` | error | 0 |
| passed | `warehouse.dim_seller.row_count_vs_staging` | error | 0 |
| passed | `warehouse.dim_product.row_count_vs_staging` | error | 0 |
| passed | `warehouse.fact_orders.row_count_vs_staging` | error | 0 |
| passed | `warehouse.fact_order_items.row_count_vs_staging` | error | 0 |
| passed | `warehouse.fact_payments.row_count_vs_staging` | error | 0 |
| passed | `warehouse.fact_reviews.row_count_vs_staging` | error | 0 |
| passed | `warehouse.fact_orders.order_id.unique` | error | 0 |
| passed | `warehouse.fact_order_items.order_key+order_item_id.unique` | error | 0 |
| passed | `warehouse.fact_payments.order_key+payment_sequential.unique` | error | 0 |
| passed | `warehouse.fact_reviews.review_id+order_key.unique` | error | 0 |
| passed | `warehouse.fact_order_items.price_vs_staging` | error | 0 |
| passed | `warehouse.fact_orders.items_total_no_fanout` | error | 0 |
| passed | `warehouse.fact_orders.freight_total_no_fanout` | error | 0 |
| passed | `warehouse.fact_orders.payment_total_no_fanout` | error | 0 |
| passed | `warehouse.fact_orders.review_count_no_fanout` | error | 0 |
| warning | `warehouse.dim_customer.missing_coordinates` | warning | 100 |
