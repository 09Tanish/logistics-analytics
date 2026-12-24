"""Unit tests for SQL helpers, raw DDL, SQL scripts and the DQ check catalogue.

These tests need no database: they check the SQL text the pipeline sends.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from olist_analytics.config import ConfigError, DatabaseSettings
from olist_analytics.db import quote_identifier, render_sql, split_sql_statements
from olist_analytics.ddl import RAW_COLLATION, all_raw_table_ddl, raw_table_ddl
from olist_analytics.quality import (
    Check,
    QualityReport,
    _sql,
    accepted_values,
    all_checks,
    foreign_key,
    not_null,
    raw_checks,
    render_markdown,
    report_to_dict,
    staging_checks,
    unique,
    value_range,
    warehouse_checks,
)
from olist_analytics.schemas import ALL_TABLES, get_table
from olist_analytics.warehouse import WAREHOUSE_SCRIPTS

DB = DatabaseSettings(
    host="localhost", port=3306, user="u", password="unused-in-these-tests"
).with_schema_prefix("olist_test")


# ---------------------------------------------------------------- db helpers
def test_quote_identifier_accepts_names_and_rejects_injection() -> None:
    assert quote_identifier("orders") == "`orders`"
    for bad in ("a`b", "a b", "x; DROP TABLE y", ""):
        with pytest.raises(ConfigError):
            quote_identifier(bad)


def test_render_sql_replaces_only_known_placeholders() -> None:
    sql = "SELECT * FROM {{raw}}.a JOIN {{staging}}.b JOIN {{warehouse}}.c -- {{other}}"
    assert render_sql(sql, DB) == (
        "SELECT * FROM `olist_test_raw`.a JOIN `olist_test_staging`.b "
        "JOIN `olist_test_warehouse`.c -- {{other}}"
    )


def test_split_sql_statements() -> None:
    script = """
-- a comment; with a semicolon
CREATE TABLE a (
    id INT
);

INSERT INTO a VALUES (1);
SELECT 1
"""
    assert split_sql_statements(script) == [
        "CREATE TABLE a (\n    id INT\n)",
        "INSERT INTO a VALUES (1)",
        "SELECT 1",
    ]


# ---------------------------------------------------------------- raw DDL
def test_raw_ddl_stores_every_column_as_text_with_binary_collation() -> None:
    ddl = raw_table_ddl(get_table("sellers"), "olist_test_raw")
    assert ddl.startswith("CREATE TABLE IF NOT EXISTS `olist_test_raw`.`sellers`")
    assert "`seller_zip_code_prefix` VARCHAR(255) NOT NULL" in ddl
    assert "PRIMARY KEY (`_load_id`, `_record_number`)" in ddl
    assert "REFERENCES `olist_test_raw`.`etl_load_log` (`load_id`)" in ddl
    assert f"COLLATE = {RAW_COLLATION}" in ddl
    assert RAW_COLLATION == "utf8mb4_bin"


def test_raw_ddl_uses_mediumtext_for_free_text_and_keeps_source_typos() -> None:
    reviews = raw_table_ddl(get_table("order_reviews"), "r")
    assert "`review_comment_message` MEDIUMTEXT NOT NULL" in reviews
    products = raw_table_ddl(get_table("products"), "r")
    assert "`product_name_lenght`" in products
    assert len(all_raw_table_ddl("r")) == len(ALL_TABLES)


# ---------------------------------------------------------------- SQL scripts
SQL_FILES = sorted((Path(__file__).parents[1] / "sql").rglob("*.sql"))


@pytest.mark.parametrize("path", SQL_FILES, ids=lambda p: p.relative_to(p.parents[1]).as_posix())
def test_sql_scripts_render_and_split_cleanly(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    rendered = render_sql(text, DB)
    leftover = re.findall(r"\{\{\s*\w+\s*\}\}", rendered)
    assert leftover == [], leftover
    statements = split_sql_statements(rendered)
    assert statements, path
    for statement in statements:
        assert not statement.rstrip().endswith(";")


def test_layer_scripts_never_name_a_real_schema_directly() -> None:
    for path in SQL_FILES:
        if "setup" in path.parts:
            continue  # setup creates the schemas by name
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\bolist_(raw|staging|warehouse|dw)\b", text), path


def test_staging_tables_do_not_assume_one_order_per_customer() -> None:
    text = (Path(__file__).parents[1] / "sql/staging/01_staging_tables.sql").read_text("utf-8")
    orders = text.split("CREATE TABLE {{staging}}.orders", 1)[1].split(";", 1)[0]
    assert "UNIQUE KEY" not in orders
    reviews = text.split("CREATE TABLE {{staging}}.order_reviews", 1)[1].split(";", 1)[0]
    assert "PRIMARY KEY (review_id, order_id)" in reviews


def test_kpi_views_exist_only_while_the_warehouse_is_complete() -> None:
    """The first warehouse script drops every view that the last one creates."""
    folder = Path(__file__).parents[1] / "sql/warehouse"
    created = split_sql_statements((folder / "04_kpi_views.sql").read_text("utf-8"))
    names = []
    for statement in created:
        # INVOKER: a view must never show more than its reader may read.
        match = re.match(r"CREATE OR REPLACE SQL SECURITY INVOKER VIEW (\S+) AS\n", statement)
        assert match, statement[:80]
        names.append(match.group(1))
        # TiDB rounds AVG() before the final rounding, so the engines would disagree.
        assert not re.search(r"\bAVG\s*\(", statement, re.IGNORECASE), match.group(1)
    first = split_sql_statements((folder / "01_warehouse_tables.sql").read_text("utf-8"))[0]
    assert first.startswith("DROP VIEW IF EXISTS\n")
    assert sorted(re.findall(r"\{\{warehouse\}\}\.\w+", first)) == sorted(names)
    assert WAREHOUSE_SCRIPTS[0] == "01_warehouse_tables.sql"
    assert WAREHOUSE_SCRIPTS[-1] == "04_kpi_views.sql"


# ---------------------------------------------------------------- DQ catalogue
def test_check_catalogue_is_complete_and_ids_unique() -> None:
    checks = all_checks()
    ids = [c.check_id for c in checks]
    assert len(ids) == len(set(ids))
    assert len(checks) == len(raw_checks()) + len(staging_checks()) + len(warehouse_checks())
    assert len(checks) == 156
    assert {c.layer for c in checks} == {"raw", "staging", "warehouse"}
    assert {c.severity for c in checks} == {"error", "warning"}


def test_check_types_cover_the_required_rule_families() -> None:
    types = {c.check_type for c in all_checks()}
    required = {
        "not_null",
        "unique",
        "foreign_key",
        "accepted_values",
        "value_range",
        "date_range",
        "duplicate",
        "row_count",
        "reconciliation",
        "sum_reconciliation",
    }
    assert required <= types, required - types


def test_every_raw_table_has_row_count_and_duplicate_checks() -> None:
    by_table: dict[str, set[str]] = {}
    for check in raw_checks():
        by_table.setdefault(check.table, set()).add(check.check_type)
    for table in ALL_TABLES:
        assert {"row_count", "duplicate", "malformed"} <= by_table[table.name], table.name


def test_staging_reconciles_every_table_with_raw() -> None:
    reconciled = {c.table for c in staging_checks() if c.check_id.endswith(".reconcile_raw")}
    assert reconciled == {t.name for t in ALL_TABLES}


@pytest.mark.parametrize("check", all_checks(), ids=lambda c: c.check_id)
def test_check_sql_renders_to_safe_text(check: Check) -> None:
    for statement in (check.sql, check.sample_sql):
        if statement is None:
            continue
        rendered = render_sql(statement, DB)
        assert "{{" not in rendered
        assert rendered.lstrip().upper().startswith("SELECT")
        assert ";" not in rendered
        clause = _sql(statement, DB)
        assert clause.compile().params == {}  # colons escaped: no accidental bind params
    if check.sample_sql:
        assert check.sample_sql.rstrip().endswith("ORDER BY 1 LIMIT 5")


def test_factory_sql_shapes() -> None:
    assert not_null("staging", "orders", "order_id", ["order_id"]).sql == (
        "SELECT COUNT(*) FROM {{staging}}.`orders` WHERE `order_id` IS NULL"
    )
    assert "HAVING COUNT(*) > 1" in unique("raw", "t", ["a", "b"]).sql
    fk = foreign_key("staging", "order_items", ["order_id"], "orders", ["order_id"])
    assert "NOT EXISTS" in fk.sql
    assert fk.check_id == "staging.order_items.order_id.fk.orders"
    av = accepted_values("staging", "t", "c", ["b", "a'x"], ["k"])
    assert "NOT IN ('a''x', 'b')" in av.sql
    vr = value_range("staging", "t", "c", 1, 5, ["k"])
    assert "< 1" in vr.sql
    assert "> 5" in vr.sql


def test_empty_report_renders() -> None:
    report = QualityReport(
        is_synthetic=True, results=(), cleaning_audit=(), issues_by_rule=(), quarantine_by_rule=()
    )
    assert report.ok
    assert report.summary["total"] == 0
    assert "SYNTHETIC" in render_markdown(report).upper()
    assert report_to_dict(report)["summary"] == report.summary
