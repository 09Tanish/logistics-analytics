"""Reusable data-quality framework.

A :class:`Check` is a SQL query that returns the number of *violating*
records, plus a severity:

* ``error``: any violation fails the check (data must not be used as is);
* ``warning``: violations are reported but expected or tolerable.

Check factories cover null constraints, uniqueness, referential integrity,
accepted values, value ranges, date ranges, date ordering, duplicate
detection, row-count reconciliation and sum reconciliation. Suites for the
raw, staging and warehouse layers are built from them. SQL uses
``{{raw}}``/``{{staging}}``/``{{warehouse}}`` placeholders, so the same checks run
against any schema set.

Results are stored in ``<staging>.dq_run_log`` / ``dq_check_results`` and
rendered as a Markdown + JSON report. Reports contain no timestamps or run
IDs, so they are reproducible for identical input data.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from sqlalchemy import Connection, Engine, TextClause, text

from olist_analytics.cleaning import BR_STATES, SPECS
from olist_analytics.config import DatabaseSettings, Layer
from olist_analytics.db import bulk_insert, quote_identifier, render_sql
from olist_analytics.logging_utils import get_logger
from olist_analytics.schemas import ALL_TABLES, ORDER_STATUSES, PAYMENT_TYPES

log = get_logger(__name__)

CheckSeverity = Literal["error", "warning"]
CheckStatus = Literal["passed", "failed", "warning"]


@dataclass(frozen=True, slots=True)
class Check:
    """One data-quality rule. ``sql`` returns a single integer: violations."""

    check_id: str
    layer: Layer
    table: str
    check_type: str
    severity: CheckSeverity
    description: str
    sql: str
    sample_sql: str | None = None  # returns up to 5 example record keys


@dataclass(frozen=True, slots=True)
class CheckResult:
    check_id: str
    layer: str
    table: str
    check_type: str
    severity: CheckSeverity
    description: str
    status: CheckStatus
    violations: int
    samples: tuple[str, ...]


# ---------------------------------------------------------------- helpers
def _t(layer: Layer, table: str) -> str:
    """Placeholder-qualified table reference, e.g. ``{{staging}}.`orders```."""
    return "{{" + layer + "}}." + quote_identifier(table)


def _cols(columns: Sequence[str]) -> str:
    return ", ".join(quote_identifier(c) for c in columns)


def _key_expr(columns: Sequence[str]) -> str:
    return "CONCAT_WS('|', " + _cols(columns) + ")"


def _sql_list(values: Iterable[str]) -> str:
    # Values are project constants (never user input); quotes are still escaped.
    return ", ".join("'" + v.replace("'", "''") + "'" for v in sorted(values))


# ---------------------------------------------------------------- check factories
def not_null(
    layer: Layer, table: str, column: str, key: Sequence[str], severity: CheckSeverity = "error"
) -> Check:
    where = f"{quote_identifier(column)} IS NULL"
    return Check(
        f"{layer}.{table}.{column}.not_null",
        layer,
        table,
        "not_null",
        severity,
        f"{table}.{column} must not be NULL",
        f"SELECT COUNT(*) FROM {_t(layer, table)} WHERE {where}",
        f"SELECT {_key_expr(key)} FROM {_t(layer, table)} WHERE {where} ORDER BY 1 LIMIT 5",
    )


def unique(
    layer: Layer, table: str, columns: Sequence[str], severity: CheckSeverity = "error"
) -> Check:
    cols = _cols(columns)
    grouped = f"SELECT {cols} FROM {_t(layer, table)} GROUP BY {cols} HAVING COUNT(*) > 1"
    return Check(
        f"{layer}.{table}.{'+'.join(columns)}.unique",
        layer,
        table,
        "unique",
        severity,
        f"({', '.join(columns)}) must be unique in {table}",
        f"SELECT COUNT(*) FROM ({grouped}) AS d",
        f"SELECT {_key_expr(columns)} FROM ({grouped}) AS d ORDER BY 1 LIMIT 5",
    )


def foreign_key(
    layer: Layer,
    child: str,
    columns: Sequence[str],
    parent: str,
    parent_columns: Sequence[str],
    severity: CheckSeverity = "error",
    parent_layer: Layer | None = None,
) -> Check:
    join = " AND ".join(
        f"p.{quote_identifier(pc)} = c.{quote_identifier(cc)}"
        for cc, pc in zip(columns, parent_columns, strict=True)
    )
    not_null_child = " AND ".join(f"c.{quote_identifier(c)} IS NOT NULL" for c in columns)
    orphan = (
        f"FROM {_t(layer, child)} AS c WHERE {not_null_child} AND NOT EXISTS "
        f"(SELECT 1 FROM {_t(parent_layer or layer, parent)} AS p WHERE {join})"
    )
    child_key = "CONCAT_WS('|', " + ", ".join(f"c.{quote_identifier(c)}" for c in columns) + ")"
    return Check(
        f"{layer}.{child}.{'+'.join(columns)}.fk.{parent}",
        layer,
        child,
        "foreign_key",
        severity,
        f"{child}.({', '.join(columns)}) must exist in {parent}",
        f"SELECT COUNT(*) {orphan}",
        f"SELECT DISTINCT {child_key} {orphan} ORDER BY 1 LIMIT 5",
    )


def accepted_values(
    layer: Layer,
    table: str,
    column: str,
    values: Iterable[str],
    key: Sequence[str],
    severity: CheckSeverity = "error",
) -> Check:
    quoted = quote_identifier(column)
    where = f"{quoted} IS NOT NULL AND {quoted} NOT IN ({_sql_list(values)})"
    return Check(
        f"{layer}.{table}.{column}.accepted_values",
        layer,
        table,
        "accepted_values",
        severity,
        f"{table}.{column} must be one of the documented values",
        f"SELECT COUNT(*) FROM {_t(layer, table)} WHERE {where}",
        f"SELECT CONCAT({_key_expr(key)}, ' = ', {quote_identifier(column)}) "
        f"FROM {_t(layer, table)} WHERE {where} ORDER BY 1 LIMIT 5",
    )


def value_range(
    layer: Layer,
    table: str,
    column: str,
    minimum: float | None,
    maximum: float | None,
    key: Sequence[str],
    severity: CheckSeverity = "error",
) -> Check:
    parts = []
    if minimum is not None:
        parts.append(f"{quote_identifier(column)} < {minimum}")
    if maximum is not None:
        parts.append(f"{quote_identifier(column)} > {maximum}")
    where = " OR ".join(parts)
    bounds = f"[{'-inf' if minimum is None else minimum}, {'inf' if maximum is None else maximum}]"
    return Check(
        f"{layer}.{table}.{column}.range",
        layer,
        table,
        "value_range",
        severity,
        f"{table}.{column} must be within {bounds}",
        f"SELECT COUNT(*) FROM {_t(layer, table)} WHERE {where}",
        f"SELECT CONCAT({_key_expr(key)}, ' = ', {quote_identifier(column)}) "
        f"FROM {_t(layer, table)} WHERE {where} ORDER BY 1 LIMIT 5",
    )


def date_range(
    layer: Layer,
    table: str,
    column: str,
    earliest: str,
    latest: str,
    key: Sequence[str],
    severity: CheckSeverity = "warning",
) -> Check:
    col = quote_identifier(column)
    where = f"{col} < '{earliest}' OR {col} > '{latest} 23:59:59'"
    return Check(
        f"{layer}.{table}.{column}.date_range",
        layer,
        table,
        "date_range",
        severity,
        f"{table}.{column} must be between {earliest} and {latest}",
        f"SELECT COUNT(*) FROM {_t(layer, table)} WHERE {where}",
        f"SELECT CONCAT({_key_expr(key)}, ' = ', {col}) FROM {_t(layer, table)} "
        f"WHERE {where} ORDER BY 1 LIMIT 5",
    )


def date_order(
    layer: Layer,
    table: str,
    earlier: str,
    later: str,
    key: Sequence[str],
    severity: CheckSeverity = "warning",
) -> Check:
    where = f"{quote_identifier(later)} < {quote_identifier(earlier)}"
    return Check(
        f"{layer}.{table}.{earlier}<={later}",
        layer,
        table,
        "date_order",
        severity,
        f"{table}.{earlier} must not be after {later}",
        f"SELECT COUNT(*) FROM {_t(layer, table)} WHERE {where}",
        f"SELECT {_key_expr(key)} FROM {_t(layer, table)} WHERE {where} ORDER BY 1 LIMIT 5",
    )


def duplicate_rows(layer: Layer, table: str, columns: Sequence[str], where: str = "1 = 1") -> Check:
    cols = _cols(columns)
    return Check(
        f"{layer}.{table}.exact_duplicates",
        layer,
        table,
        "duplicate",
        "warning",
        f"rows of {table} that exactly duplicate an earlier row (all source columns)",
        f"SELECT COUNT(*) - (SELECT COUNT(*) FROM (SELECT DISTINCT {cols} FROM "
        f"{_t(layer, table)} WHERE {where}) AS d) FROM {_t(layer, table)} WHERE {where}",
    )


def equal_values(
    check_id: str,
    layer: Layer,
    table: str,
    check_type: str,
    description: str,
    left_sql: str,
    right_sql: str,
    tolerance: float = 0,
    severity: CheckSeverity = "error",
) -> Check:
    """Violation (=1) when two scalar queries differ by more than ``tolerance``."""
    return Check(
        check_id,
        layer,
        table,
        check_type,
        severity,
        description,
        f"SELECT CASE WHEN ABS(COALESCE(({left_sql}), 0) - COALESCE(({right_sql}), 0)) "
        f"> {tolerance} THEN 1 ELSE 0 END",
    )


def custom(
    check_id: str,
    layer: Layer,
    table: str,
    check_type: str,
    description: str,
    count_sql: str,
    sample_sql: str | None = None,
    severity: CheckSeverity = "warning",
) -> Check:
    return Check(check_id, layer, table, check_type, severity, description, count_sql, sample_sql)


# ---------------------------------------------------------------- suites
def _latest_load(table: str) -> str:
    return (
        "(SELECT MAX(load_id) FROM {{raw}}.etl_load_log "
        f"WHERE table_name = '{table}' AND status = 'succeeded')"
    )


def raw_checks() -> list[Check]:
    checks: list[Check] = []
    for table in ALL_TABLES:
        latest = _latest_load(table.name)
        checks.append(
            equal_values(
                f"raw.{table.name}.row_count_vs_load_log",
                "raw",
                table.name,
                "row_count",
                f"rows in raw.{table.name} (latest load) equal rows_loaded in etl_load_log",
                f"SELECT COUNT(*) FROM {_t('raw', table.name)} WHERE _load_id = {latest}",
                f"SELECT rows_loaded FROM {{{{raw}}}}.etl_load_log WHERE load_id = {latest}",
            )
        )
        checks.append(
            custom(
                f"raw.{table.name}.rejected_records",
                "raw",
                table.name,
                "malformed",
                f"source records of {table.file_name} rejected during the latest load",
                f"SELECT COUNT(*) FROM {{{{raw}}}}.etl_load_rejects WHERE load_id = {latest}",
                "SELECT CONCAT('line ', line_number, ': ', reason) "
                f"FROM {{{{raw}}}}.etl_load_rejects WHERE load_id = {latest} ORDER BY 1 LIMIT 5",
            )
        )
        checks.append(duplicate_rows("raw", table.name, table.column_names, f"_load_id = {latest}"))
    return checks


def _staging_key(table: str) -> tuple[str, ...]:
    pk = SPECS[table].table.primary_key
    return pk if pk else ("_record_number",)


def staging_checks() -> list[Check]:
    checks: list[Check] = []
    # Null constraints on required columns, uniqueness of keys.
    for name, spec in SPECS.items():
        key = _staging_key(name)
        for column in sorted(spec.required):
            checks.append(not_null("staging", name, spec.staging_name(column), key))
        if spec.table.primary_key:
            checks.append(unique("staging", name, spec.table.primary_key))
    checks.append(unique("staging", "zip_code_locations", ("zip_code_prefix",)))

    # Referential integrity: enforced relationships (errors) ...
    for table in ALL_TABLES:
        for fk in table.foreign_keys:
            if fk.enforced:
                checks.append(
                    foreign_key("staging", table.name, fk.columns, fk.ref_table, fk.ref_columns)
                )
    # ... and soft relationships that are known to have gaps (warnings).
    checks.append(
        foreign_key(
            "staging",
            "customers",
            ("customer_zip_code_prefix",),
            "zip_code_locations",
            ("zip_code_prefix",),
            "warning",
        )
    )
    checks.append(
        foreign_key(
            "staging",
            "sellers",
            ("seller_zip_code_prefix",),
            "zip_code_locations",
            ("zip_code_prefix",),
            "warning",
        )
    )
    checks.append(
        foreign_key(
            "staging",
            "products",
            ("product_category_name",),
            "category_translation",
            ("product_category_name",),
        )
    )

    # Accepted values and ranges.
    checks += [
        accepted_values("staging", "orders", "order_status", ORDER_STATUSES, ("order_id",)),
        accepted_values(
            "staging",
            "order_payments",
            "payment_type",
            PAYMENT_TYPES,
            ("order_id", "payment_sequential"),
        ),
        accepted_values("staging", "customers", "customer_state", BR_STATES, ("customer_id",)),
        accepted_values("staging", "sellers", "seller_state", BR_STATES, ("seller_id",)),
        value_range("staging", "order_reviews", "review_score", 1, 5, ("review_id", "order_id")),
        value_range("staging", "order_items", "price", 0, None, ("order_id", "order_item_id")),
        value_range(
            "staging", "order_items", "freight_value", 0, None, ("order_id", "order_item_id")
        ),
        value_range(
            "staging",
            "order_payments",
            "payment_value",
            0,
            None,
            ("order_id", "payment_sequential"),
        ),
        value_range(
            "staging",
            "order_payments",
            "payment_installments",
            1,
            24,
            ("order_id", "payment_sequential"),
            "warning",
        ),
        value_range("staging", "products", "product_weight_g", 1, None, ("product_id",), "warning"),
    ]

    # Valid date ranges (the Olist sales period is 2016-2018).
    checks += [
        date_range(
            "staging",
            "orders",
            "order_purchase_timestamp",
            "2016-01-01",
            "2018-12-31",
            ("order_id",),
        ),
        date_range(
            "staging",
            "orders",
            "order_estimated_delivery_date",
            "2016-01-01",
            "2019-12-31",
            ("order_id",),
        ),
        date_range(
            "staging",
            "order_items",
            "shipping_limit_date",
            "2016-01-01",
            "2019-12-31",
            ("order_id", "order_item_id"),
        ),
        date_range(
            "staging",
            "order_reviews",
            "review_answer_timestamp",
            "2016-01-01",
            "2019-12-31",
            ("review_id", "order_id"),
        ),
    ]
    # Chronological order of the order lifecycle.
    for earlier, later in (
        ("order_purchase_timestamp", "order_approved_at"),
        ("order_purchase_timestamp", "order_delivered_carrier_date"),
        ("order_approved_at", "order_delivered_carrier_date"),
        ("order_delivered_carrier_date", "order_delivered_customer_date"),
        ("order_purchase_timestamp", "order_delivered_customer_date"),
    ):
        checks.append(date_order("staging", "orders", earlier, later, ("order_id",)))

    # Cardinality assumptions and cross-table consistency (warnings).
    checks += [
        unique("staging", "orders", ("customer_id",), "warning"),
        custom(
            "staging.orders.without_items",
            "staging",
            "orders",
            "completeness",
            "orders with no items (e.g. canceled/unavailable orders)",
            "SELECT COUNT(*) FROM {{staging}}.orders AS o WHERE NOT EXISTS "
            "(SELECT 1 FROM {{staging}}.order_items AS i WHERE i.order_id = o.order_id)",
            "SELECT o.order_id FROM {{staging}}.orders AS o WHERE NOT EXISTS "
            "(SELECT 1 FROM {{staging}}.order_items AS i WHERE i.order_id = o.order_id) "
            "ORDER BY 1 LIMIT 5",
        ),
        custom(
            "staging.orders.without_payments",
            "staging",
            "orders",
            "completeness",
            "orders with no payment record",
            "SELECT COUNT(*) FROM {{staging}}.orders AS o WHERE NOT EXISTS "
            "(SELECT 1 FROM {{staging}}.order_payments AS p WHERE p.order_id = o.order_id)",
            "SELECT o.order_id FROM {{staging}}.orders AS o WHERE NOT EXISTS "
            "(SELECT 1 FROM {{staging}}.order_payments AS p WHERE p.order_id = o.order_id) "
            "ORDER BY 1 LIMIT 5",
        ),
        custom(
            "staging.orders.payment_vs_items_total",
            "staging",
            "orders",
            "consistency",
            "orders whose payments differ from items + freight by more than 0.01",
            "SELECT COUNT(*) FROM (SELECT i.order_id FROM (SELECT order_id, "
            "SUM(price + freight_value) AS t FROM {{staging}}.order_items GROUP BY order_id) AS i "
            "JOIN (SELECT order_id, SUM(payment_value) AS t FROM {{staging}}.order_payments "
            "GROUP BY order_id) AS p ON p.order_id = i.order_id WHERE ABS(i.t - p.t) > 0.01) AS d",
        ),
        custom(
            "staging.quarantine.records",
            "staging",
            "quarantine",
            "quarantine",
            "records quarantined by the latest staging run",
            "SELECT COUNT(*) FROM {{staging}}.quarantine",
            "SELECT CONCAT(table_name, ' #', record_number, ': ', rule_id) "
            "FROM {{staging}}.quarantine ORDER BY 1 LIMIT 5",
        ),
    ]

    # Raw-to-staging reconciliation for the latest run.
    latest_run = "(SELECT MAX(run_id) FROM {{staging}}.staging_run_log WHERE status = 'succeeded')"
    for table in ALL_TABLES:
        stats = (
            f"FROM {{{{staging}}}}.staging_table_stats WHERE run_id = {latest_run} "
            f"AND table_name = '{table.name}'"
        )
        checks.append(
            equal_values(
                f"staging.{table.name}.reconcile_raw",
                "staging",
                table.name,
                "reconciliation",
                f"raw rows = staged + exact duplicates removed + quarantined ({table.name})",
                f"SELECT raw_rows {stats}",
                f"SELECT staged_rows + exact_duplicates_removed + quarantined_rows {stats}",
            )
        )
        source_rows = (
            f"SELECT COUNT(*) FROM {_t('staging', table.name)} WHERE _record_number IS NOT NULL"
        )
        checks.append(
            equal_values(
                f"staging.{table.name}.reconcile_table",
                "staging",
                table.name,
                "reconciliation",
                f"staged_rows in staging_table_stats = rows in staging.{table.name}",
                f"SELECT staged_rows {stats}",
                source_rows,
            )
        )
        checks.append(
            custom(
                f"staging.{table.name}.issues_traceable",
                "staging",
                "record_issues",
                "traceability",
                f"record_issues tracing to {table.name} without a matching raw record "
                "(raw_load_id, source_record_number)",
                "SELECT COUNT(*) FROM {{staging}}.record_issues AS i "
                f"WHERE i.source_table = '{table.name}' AND NOT EXISTS (SELECT 1 FROM "
                f"{_t('raw', table.name)} AS r WHERE r._load_id = i.raw_load_id "
                "AND r._record_number = i.source_record_number)",
                "SELECT CONCAT(i.issue_id, ': ', i.rule_id, ' #', i.source_record_number) "
                "FROM {{staging}}.record_issues AS i "
                f"WHERE i.source_table = '{table.name}' AND NOT EXISTS (SELECT 1 FROM "
                f"{_t('raw', table.name)} AS r WHERE r._load_id = i.raw_load_id "
                "AND r._record_number = i.source_record_number) ORDER BY 1 LIMIT 5",
                severity="error",
            )
        )
        # Unrolls each JSON array with a recursive CTE (one row per array element),
        # because TiDB has no JSON_TABLE. The hint lifts the default limit of 1000
        # recursion steps, so groups of any size are checked completely.
        removed = (
            "SELECT COUNT(*) FROM (WITH RECURSIVE copies AS ("
            "SELECT group_id, 0 AS i, JSON_LENGTH(removed_record_numbers) AS n "
            f"FROM {{{{staging}}}}.duplicate_groups WHERE table_name = '{table.name}' "
            "UNION ALL SELECT group_id, i + 1, n FROM copies WHERE i + 1 < n) "
            "SELECT group_id, i FROM copies) AS c "
            "JOIN {{staging}}.duplicate_groups AS d ON d.group_id = c.group_id "
            f"JOIN {_t('staging', table.name)} AS s ON s._record_number = "
            "CAST(JSON_EXTRACT(d.removed_record_numbers, CONCAT('$[', c.i, ']')) AS UNSIGNED)"
        )
        survivor_missing = (
            "SELECT COUNT(*) FROM {{staging}}.duplicate_groups AS d "
            f"WHERE d.table_name = '{table.name}' AND NOT EXISTS (SELECT 1 FROM "
            f"{_t('staging', table.name)} AS s "
            "WHERE s._record_number = d.survivor_record_number) AND NOT EXISTS (SELECT 1 FROM "
            "{{staging}}.quarantine AS q WHERE q.table_name = d.table_name "
            "AND q.record_number = d.survivor_record_number)"
        )
        checks.append(
            custom(
                f"staging.{table.name}.duplicate_groups_consistent",
                "staging",
                "duplicate_groups",
                "duplicate_audit",
                f"duplicate groups of {table.name} whose survivor is neither staged nor "
                "quarantined, plus removed copies that are still staged",
                "SELECT /*+ SET_VAR(cte_max_recursion_depth = 4294967295) */ "
                f"({survivor_missing}) + ({removed})",
                severity="error",
            )
        )
    checks += [
        custom(
            "staging.record_issues.load_matches_run",
            "staging",
            "record_issues",
            "traceability",
            "record_issues whose raw_load_id or source_file differs from the load staged "
            "by that run",
            "SELECT COUNT(*) FROM {{staging}}.record_issues AS i "
            "LEFT JOIN {{staging}}.staging_table_stats AS s ON s.run_id = i.run_id "
            "AND s.table_name = i.source_table COLLATE utf8mb4_bin "
            "LEFT JOIN {{raw}}.etl_load_log AS l ON l.load_id = i.raw_load_id "
            "WHERE s.raw_load_id IS NULL OR s.raw_load_id <> i.raw_load_id "
            "OR l.file_name IS NULL OR l.file_name <> i.source_file COLLATE utf8mb4_bin",
            severity="error",
        ),
        custom(
            "staging.duplicate_groups.match_removed_counts",
            "staging",
            "duplicate_groups",
            "duplicate_audit",
            "tables whose duplicate groups do not add up to exact_duplicates_removed in "
            "staging_table_stats (latest run), or that point to another raw load",
            "SELECT COUNT(*) FROM {{staging}}.staging_table_stats AS s LEFT JOIN "
            "(SELECT run_id, table_name, MIN(raw_load_id) AS lo, MAX(raw_load_id) AS hi, "
            "SUM(copies_removed) AS n FROM {{staging}}.duplicate_groups "
            "GROUP BY run_id, table_name) AS d ON d.run_id = s.run_id "
            "AND d.table_name = s.table_name COLLATE utf8mb4_bin "
            f"WHERE s.run_id = {latest_run} AND (COALESCE(d.n, 0) <> s.exact_duplicates_removed "
            "OR (d.n IS NOT NULL AND (d.lo <> s.raw_load_id OR d.hi <> s.raw_load_id)))",
            severity="error",
        ),
        custom(
            "staging.record_issues.pipeline_rows_documented",
            "staging",
            "record_issues",
            "traceability",
            "pipeline-origin issues without a matching supplemental category_translation row",
            "SELECT COUNT(*) FROM {{staging}}.record_issues AS i "
            "WHERE i.record_origin = 'pipeline' AND NOT EXISTS (SELECT 1 FROM "
            "{{staging}}.category_translation AS c WHERE c.product_category_name = i.record_key "
            "AND c.is_supplemental = 1 AND c._record_number IS NULL)",
            severity="error",
        ),
    ]
    return checks


def warehouse_checks() -> list[Check]:
    pairs = (
        ("dim_customer", "customers"),
        ("dim_seller", "sellers"),
        ("dim_product", "products"),
        ("fact_orders", "orders"),
        ("fact_order_items", "order_items"),
        ("fact_payments", "order_payments"),
        ("fact_reviews", "order_reviews"),
    )
    checks = [
        equal_values(
            f"warehouse.{wh}.row_count_vs_staging",
            "warehouse",
            wh,
            "reconciliation",
            f"rows in {wh} = rows in staging.{st}",
            f"SELECT COUNT(*) FROM {_t('warehouse', wh)}",
            f"SELECT COUNT(*) FROM {_t('staging', st)}",
        )
        for wh, st in pairs
    ]
    checks += [
        unique("warehouse", "fact_orders", ("order_id",)),
        unique("warehouse", "fact_order_items", ("order_key", "order_item_id")),
        unique("warehouse", "fact_payments", ("order_key", "payment_sequential")),
        unique("warehouse", "fact_reviews", ("review_id", "order_key")),
        equal_values(
            "warehouse.fact_order_items.price_vs_staging",
            "warehouse",
            "fact_order_items",
            "sum_reconciliation",
            "SUM(price) in fact_order_items = SUM(price) in staging.order_items",
            "SELECT SUM(price) FROM {{warehouse}}.fact_order_items",
            "SELECT SUM(price) FROM {{staging}}.order_items",
            0.005,
        ),
        equal_values(
            "warehouse.fact_orders.items_total_no_fanout",
            "warehouse",
            "fact_orders",
            "sum_reconciliation",
            "SUM(items_price_total) in fact_orders = SUM(price) in fact_order_items "
            "(no one-to-many inflation)",
            "SELECT SUM(items_price_total) FROM {{warehouse}}.fact_orders",
            "SELECT SUM(price) FROM {{warehouse}}.fact_order_items",
            0.005,
        ),
        equal_values(
            "warehouse.fact_orders.freight_total_no_fanout",
            "warehouse",
            "fact_orders",
            "sum_reconciliation",
            "SUM(freight_total) in fact_orders = SUM(freight_value) in fact_order_items",
            "SELECT SUM(freight_total) FROM {{warehouse}}.fact_orders",
            "SELECT SUM(freight_value) FROM {{warehouse}}.fact_order_items",
            0.005,
        ),
        equal_values(
            "warehouse.fact_orders.payment_total_no_fanout",
            "warehouse",
            "fact_orders",
            "sum_reconciliation",
            "SUM(payment_total) in fact_orders = SUM(payment_value) in fact_payments",
            "SELECT SUM(payment_total) FROM {{warehouse}}.fact_orders",
            "SELECT SUM(payment_value) FROM {{warehouse}}.fact_payments",
            0.005,
        ),
        equal_values(
            "warehouse.fact_orders.review_count_no_fanout",
            "warehouse",
            "fact_orders",
            "sum_reconciliation",
            "SUM(review_count) in fact_orders = rows in fact_reviews",
            "SELECT SUM(review_count) FROM {{warehouse}}.fact_orders",
            "SELECT COUNT(*) FROM {{warehouse}}.fact_reviews",
        ),
        custom(
            "warehouse.dim_customer.missing_coordinates",
            "warehouse",
            "dim_customer",
            "completeness",
            "customers whose zip prefix has no known coordinates",
            "SELECT COUNT(*) FROM {{warehouse}}.dim_customer WHERE latitude IS NULL",
            "SELECT customer_id FROM {{warehouse}}.dim_customer WHERE latitude IS NULL "
            "ORDER BY 1 LIMIT 5",
        ),
    ]
    return checks


def all_checks(layers: Iterable[Layer] = ("raw", "staging", "warehouse")) -> list[Check]:
    suites = {"raw": raw_checks, "staging": staging_checks, "warehouse": warehouse_checks}
    return [check for layer in layers for check in suites[layer]()]


# ---------------------------------------------------------------- execution
def _sql(statement: str, db: DatabaseSettings) -> TextClause:
    """Render placeholders; escape ':' (check SQL never uses bind parameters)."""
    return text(render_sql(statement, db).replace(":", r"\:"))


def run_check(conn: Connection, check: Check, db: DatabaseSettings) -> CheckResult:
    violations = int(conn.execute(_sql(check.sql, db)).scalar_one() or 0)
    samples: tuple[str, ...] = ()
    if violations and check.sample_sql:
        rows = conn.execute(_sql(check.sample_sql, db)).all()
        samples = tuple(str(r[0]) for r in rows)
    if violations == 0:
        status: CheckStatus = "passed"
    elif check.severity == "error":
        status = "failed"
    else:
        status = "warning"
    return CheckResult(
        check.check_id,
        check.layer,
        check.table,
        check.check_type,
        check.severity,
        check.description,
        status,
        violations,
        samples,
    )


@dataclass(frozen=True, slots=True)
class QualityReport:
    is_synthetic: bool | None
    results: tuple[CheckResult, ...]
    cleaning_audit: tuple[tuple[str, str, int], ...]
    issues_by_rule: tuple[tuple[str, str, str, int], ...]
    quarantine_by_rule: tuple[tuple[str, str, int], ...]

    @property
    def summary(self) -> dict[str, int]:
        counts = Counter(r.status for r in self.results)
        return {
            "total": len(self.results),
            "passed": counts["passed"],
            "failed": counts["failed"],
            "warnings": counts["warning"],
        }

    @property
    def ok(self) -> bool:
        return self.summary["failed"] == 0


def _staging_context(
    conn: Connection, db: DatabaseSettings
) -> tuple[
    bool | None,
    tuple[tuple[str, str, int], ...],
    tuple[tuple[str, str, str, int], ...],
    tuple[tuple[str, str, int], ...],
]:
    s = quote_identifier(db.staging_schema)
    run = conn.execute(
        text(
            f"SELECT run_id, is_synthetic FROM {s}.staging_run_log "
            "WHERE status = 'succeeded' ORDER BY run_id DESC LIMIT 1"
        )
    ).first()
    if run is None:
        return None, (), (), ()
    audit = conn.execute(
        text(
            f"SELECT table_name, rule_id, rows_affected FROM {s}.cleaning_audit "
            "WHERE run_id = :r ORDER BY table_name, rule_id"
        ),
        {"r": run[0]},
    ).all()
    issues = conn.execute(
        text(
            f"SELECT table_name, rule_id, severity, COUNT(*) FROM {s}.record_issues "
            "GROUP BY table_name, rule_id, severity ORDER BY table_name, rule_id"
        )
    ).all()
    quarantine = conn.execute(
        text(
            f"SELECT table_name, rule_id, COUNT(*) FROM {s}.quarantine "
            "GROUP BY table_name, rule_id ORDER BY table_name, rule_id"
        )
    ).all()
    return (
        bool(run[1]),
        tuple((str(a), str(b), int(c)) for a, b, c in audit),
        tuple((str(a), str(b), str(c), int(d)) for a, b, c, d in issues),
        tuple((str(a), str(b), int(c)) for a, b, c in quarantine),
    )


def run_quality(
    engine: Engine,
    db: DatabaseSettings,
    checks: Sequence[Check] | None = None,
    record: bool = True,
) -> QualityReport:
    """Run checks (default: all layers), store results, return the report."""
    selected = list(checks) if checks is not None else all_checks()
    started = datetime.now(UTC).replace(tzinfo=None)
    with engine.connect() as conn:
        results = tuple(run_check(conn, check, db) for check in selected)
        context = _staging_context(conn, db)
    report = QualityReport(context[0], results, context[1], context[2], context[3])
    summary = report.summary
    log.info(
        "Data quality: %d checks, %d passed, %d failed, %d warnings",
        summary["total"],
        summary["passed"],
        summary["failed"],
        summary["warnings"],
    )
    if record:
        _record(engine, db, report, started)
    return report


def _record(engine: Engine, db: DatabaseSettings, report: QualityReport, started: datetime) -> None:
    s = quote_identifier(db.staging_schema)
    summary = report.summary
    with engine.begin() as conn:
        run_id = conn.execute(
            text(
                f"INSERT INTO {s}.dq_run_log (staging_run_id, total_checks, passed, failed, "
                "warnings, started_at_utc, finished_at_utc) VALUES ((SELECT MAX(run_id) FROM "
                f"{s}.staging_run_log WHERE status = 'succeeded'), :t, :p, :f, :w, :s, :e)"
            ),
            {
                "t": summary["total"],
                "p": summary["passed"],
                "f": summary["failed"],
                "w": summary["warnings"],
                "s": started,
                "e": datetime.now(UTC).replace(tzinfo=None),
            },
        ).lastrowid
        bulk_insert(
            conn,
            f"{db.staging_schema}.dq_check_results",
            (
                "dq_run_id",
                "check_id",
                "layer",
                "table_name",
                "check_type",
                "severity",
                "status",
                "violations",
                "description",
            ),
            (
                (
                    run_id,
                    r.check_id[:120],
                    r.layer,
                    r.table,
                    r.check_type,
                    r.severity,
                    r.status,
                    r.violations,
                    r.description[:500],
                )
                for r in report.results
            ),
        )


# ---------------------------------------------------------------- reporting
def report_to_dict(report: QualityReport) -> dict[str, object]:
    return {
        "dataset": _dataset_label(report.is_synthetic),
        "summary": report.summary,
        "results": [asdict(r) | {"samples": list(r.samples)} for r in report.results],
        "cleaning_audit": [
            {"table": t, "rule_id": r, "rows_affected": n} for t, r, n in report.cleaning_audit
        ],
        "issues_by_rule": [
            {"table": t, "rule_id": r, "severity": s, "records": n}
            for t, r, s, n in report.issues_by_rule
        ],
        "quarantine_by_rule": [
            {"table": t, "rule_id": r, "records": n} for t, r, n in report.quarantine_by_rule
        ],
    }


def _dataset_label(is_synthetic: bool | None) -> str:
    if is_synthetic is None:
        return "unknown (no staging run)"
    return "SYNTHETIC sample data (not real Olist data)" if is_synthetic else "original Olist data"


def render_markdown(report: QualityReport) -> str:
    s = report.summary
    lines = [
        "# Data quality report",
        "",
        f"**Dataset:** {_dataset_label(report.is_synthetic)}",
        "",
    ]
    if report.is_synthetic:
        lines += [
            "> ⚠️ This report was produced from the **synthetic** sample. The counts "
            "describe randomly generated test data and say nothing about the real Olist "
            "business.",
            "",
        ]
    lines += [
        "## Summary",
        "",
        "| Total checks | Passed | Failed | Warnings |",
        "|---:|---:|---:|---:|",
        f"| {s['total']} | {s['passed']} | {s['failed']} | {s['warnings']} |",
        "",
        "## Affected tables",
        "",
        "| Layer | Table | Checks | Failed | Warnings | Violating records |",
        "|---|---|---:|---:|---:|---:|",
    ]
    by_table: dict[tuple[str, str], list[CheckResult]] = {}
    for r in report.results:
        by_table.setdefault((r.layer, r.table), []).append(r)
    for (layer, table), results in by_table.items():
        failed = sum(r.status == "failed" for r in results)
        warned = sum(r.status == "warning" for r in results)
        violating = sum(r.violations for r in results if r.status != "passed")
        lines.append(f"| {layer} | {table} | {len(results)} | {failed} | {warned} | {violating} |")
    problems = [r for r in report.results if r.status != "passed"]
    lines += ["", "## Failed checks and warnings", ""]
    if not problems:
        lines.append("None: every check passed.")
    else:
        lines += [
            "| Status | Check | Description | Violations | Examples |",
            "|---|---|---|---:|---|",
        ]
        for r in sorted(problems, key=lambda x: (x.status != "failed", x.check_id)):
            examples = "<br>".join(f"`{e}`" for e in r.samples) or "-"
            lines.append(
                f"| {r.status.upper()} | `{r.check_id}` | {r.description} "
                f"| {r.violations} | {examples} |"
            )
    lines += ["", "## Cleaning audit (latest staging run)", ""]
    if report.cleaning_audit:
        lines += ["| Table | Rule | Rows / values affected |", "|---|---|---:|"]
        lines += [f"| {t} | `{r}` | {n} |" for t, r, n in report.cleaning_audit]
    else:
        lines.append("No staging run recorded.")
    lines += ["", "## Flagged records (kept in staging)", ""]
    if report.issues_by_rule:
        lines += ["| Table | Rule | Severity | Records |", "|---|---|---|---:|"]
        lines += [f"| {t} | `{r}` | {sv} | {n} |" for t, r, sv, n in report.issues_by_rule]
    else:
        lines.append("None.")
    lines += ["", "## Quarantined records", ""]
    if report.quarantine_by_rule:
        lines += ["| Table | Rule | Records |", "|---|---|---:|"]
        lines += [f"| {t} | `{r}` | {n} |" for t, r, n in report.quarantine_by_rule]
    else:
        lines.append("None.")
    lines += [
        "",
        "## All checks",
        "",
        "| Status | Check | Severity | Violations |",
        "|---|---|---|---:|",
    ]
    lines += [
        f"| {r.status} | `{r.check_id}` | {r.severity} | {r.violations} |" for r in report.results
    ]
    return "\n".join(lines) + "\n"


def write_report(
    report: QualityReport, output_dir: Path, stem: str = "data_quality_report"
) -> tuple[Path, Path]:
    """Write ``<stem>.md`` and ``<stem>.json``; return their paths."""
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_dir / f"{stem}.md"
    json_path = output_dir / f"{stem}.json"
    md_path.write_text(render_markdown(report), encoding="utf-8", newline="\n")
    json_path.write_text(
        json.dumps(report_to_dict(report), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return md_path, json_path
