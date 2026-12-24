"""record_issues traceability and the duplicate audit, checked in MySQL.

SYNTHETIC data only, in the ``olist_test_*`` schemas. The duplicate audit is
recomputed independently from the raw layer with SQL.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from olist_analytics.cleaning import duplicate_row_hash
from olist_analytics.config import LAYERS, Settings, load_settings
from olist_analytics.db import error_code, make_engine, quote_identifier
from olist_analytics.ingestion import ingest_directory, init_raw_layer, latest_successful_loads
from olist_analytics.quality import run_check, staging_checks
from olist_analytics.schemas import ALL_TABLES
from olist_analytics.staging import ignored_checks, init_staging_audit, run_staging

pytestmark = pytest.mark.integration

TEST_PREFIX = "olist_test"

# record_issues as created by the previous version (no traceability columns).
LEGACY_RECORD_ISSUES = """
CREATE TABLE {stg}.record_issues (
    issue_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    run_id BIGINT UNSIGNED NOT NULL,
    table_name VARCHAR(64) NOT NULL,
    record_key VARCHAR(100) NOT NULL,
    column_name VARCHAR(64) NULL,
    rule_id VARCHAR(48) NOT NULL,
    severity ENUM('error', 'warning', 'info') NOT NULL,
    observed_value VARCHAR(255) NULL,
    action VARCHAR(255) NOT NULL,
    PRIMARY KEY (issue_id)
)
"""


@pytest.fixture(scope="module")
def settings() -> Settings:
    loaded = load_settings()
    if not loaded.db.has_usable_password:
        pytest.skip("OLIST_DB_PASSWORD not configured; MySQL integration tests skipped.")
    return replace(loaded, db=loaded.db.with_schema_prefix(TEST_PREFIX))


@pytest.fixture(scope="module")
def staged(settings: Settings, sample_dir: Path) -> Iterator[Engine]:
    """One synthetic load + staging run shared by the read-only tests below."""
    engine = make_engine(settings)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"MySQL not reachable: {exc.orig}")
    _reset(engine, settings)
    init_raw_layer(engine, settings.db, settings.project_root)
    init_staging_audit(engine, settings.db, settings.project_root)
    ingest_directory(engine, settings.db, sample_dir, allow_synthetic=True)
    run_staging(engine, settings.db, settings.project_root)
    yield engine
    engine.dispose()


def _reset(engine: Engine, settings: Settings) -> None:
    assert all(settings.db.schema_for(layer).startswith(TEST_PREFIX) for layer in LAYERS)
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for layer in LAYERS:
            schema = settings.db.schema_for(layer)
            tables = conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
                {"s": schema},
            ).scalars()
            for table in list(tables):
                conn.execute(
                    text(f"DROP TABLE {quote_identifier(schema)}.{quote_identifier(table)}")
                )
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))


def _names(settings: Settings) -> tuple[str, str]:
    return quote_identifier(settings.db.raw_schema), quote_identifier(settings.db.staging_schema)


def test_record_issues_have_complete_traceability(staged: Engine, settings: Settings) -> None:
    raw, stg = _names(settings)
    with staged.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT i.issue_id, i.table_name, i.source_table, i.record_origin, i.raw_load_id, "
                "i.source_file, i.source_record_number, i.rule_id, i.description, l.file_name, "
                "l.table_name AS log_table "
                f"FROM {stg}.record_issues AS i JOIN {raw}.etl_load_log AS l "
                "ON l.load_id = i.raw_load_id"
            )
        ).all()
        total = conn.execute(text(f"SELECT COUNT(*) FROM {stg}.record_issues")).scalar_one()
        loads = latest_successful_loads(conn, settings.db)
    assert rows and len(rows) == total
    origins = {r.record_origin for r in rows}
    assert origins == {"source", "pipeline"}
    for r in rows:
        assert r.raw_load_id == loads[r.source_table]
        assert r.source_file == r.file_name
        assert r.log_table == r.source_table  # the load belongs to the traced table
        assert r.description
        assert (r.table_name == r.source_table) == (r.record_origin == "source")


@pytest.mark.parametrize("table", [t.name for t in ALL_TABLES])
def test_each_issue_joins_exactly_one_raw_record(
    staged: Engine, settings: Settings, table: str
) -> None:
    raw, stg = _names(settings)
    with staged.connect() as conn:
        counts = conn.execute(
            text(
                "SELECT i.issue_id, COUNT(r._record_number) "
                f"FROM {stg}.record_issues AS i LEFT JOIN {raw}.{quote_identifier(table)} AS r "
                "ON r._load_id = i.raw_load_id AND r._record_number = i.source_record_number "
                "WHERE i.source_table = :t GROUP BY i.issue_id"
            ),
            {"t": table},
        ).all()
    assert all(n == 1 for _, n in counts), [i for i, n in counts if n != 1]


def test_pipeline_issue_points_to_a_product_with_that_category(
    staged: Engine, settings: Settings
) -> None:
    raw, stg = _names(settings)
    with staged.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT i.record_key, p.product_category_name, c.is_supplemental "
                f"FROM {stg}.record_issues AS i "
                f"JOIN {raw}.products AS p ON p._load_id = i.raw_load_id "
                "AND p._record_number = i.source_record_number "
                f"JOIN {stg}.category_translation AS c "
                "ON c.product_category_name = i.record_key "
                "WHERE i.record_origin = 'pipeline'"
            )
        ).all()
    assert rows
    for key, raw_category, supplemental in rows:
        assert raw_category.strip().lower() == key
        assert supplemental == 1


@pytest.mark.parametrize("table", ALL_TABLES, ids=lambda t: t.name)
def test_duplicate_groups_recomputed_from_raw_in_sql(
    staged: Engine, settings: Settings, table: object
) -> None:
    from olist_analytics.schemas import TableSchema

    assert isinstance(table, TableSchema)
    raw, stg = _names(settings)
    columns = ", ".join(quote_identifier(c) for c in table.column_names)
    with staged.connect() as conn:
        load_id = latest_successful_loads(conn, settings.db)[table.name]
        conn.execute(text("SET SESSION group_concat_max_len = 16777216"))
        expected = conn.execute(
            text(
                f"SELECT SHA2(CAST(JSON_ARRAY({columns}) AS CHAR CHARACTER SET utf8mb4), 256) "
                "AS h, MIN(_record_number), COUNT(*) - 1, "
                "GROUP_CONCAT(_record_number ORDER BY _record_number) "
                f"FROM {raw}.{quote_identifier(table.name)} WHERE _load_id = :id "
                "GROUP BY h HAVING COUNT(*) > 1 ORDER BY 2"
            ),
            {"id": load_id},
        ).all()
        actual = conn.execute(
            text(
                "SELECT row_hash, survivor_record_number, copies_removed, "
                "removed_record_numbers, raw_load_id, copies_in_source "
                f"FROM {stg}.duplicate_groups WHERE table_name = :t "
                "ORDER BY survivor_record_number"
            ),
            {"t": table.name},
        ).all()
        removed_total = conn.execute(
            text(
                f"SELECT exact_duplicates_removed FROM {stg}.staging_table_stats "
                f"WHERE table_name = :t AND run_id = (SELECT MAX(run_id) FROM "
                f"{stg}.staging_run_log WHERE status = 'succeeded')"
            ),
            {"t": table.name},
        ).scalar_one()
    assert len(actual) == len(expected)
    for (h, survivor, removed, numbers), row in zip(expected, actual, strict=True):
        all_numbers = [int(n) for n in str(numbers).split(",")]
        assert row.row_hash == h
        assert row.survivor_record_number == survivor == all_numbers[0]
        assert row.copies_removed == removed
        assert row.copies_in_source == removed + 1
        assert json.loads(row.removed_record_numbers) == all_numbers[1:]
        assert row.raw_load_id == load_id
    assert sum(row.copies_removed for row in actual) == removed_total


@pytest.mark.parametrize("table", ALL_TABLES, ids=lambda t: t.name)
def test_python_and_sql_row_hashes_agree_for_every_raw_record(
    staged: Engine, settings: Settings, table: object
) -> None:
    """The documented SQL formula reproduces the hash for all values (accents, newlines)."""
    from olist_analytics.schemas import TableSchema

    assert isinstance(table, TableSchema)
    raw, _ = _names(settings)
    columns = ", ".join(quote_identifier(c) for c in table.column_names)
    with staged.connect() as conn:
        rows = conn.execute(
            text(
                f"SELECT SHA2(CAST(JSON_ARRAY({columns}) AS CHAR CHARACTER SET utf8mb4), 256), "
                f"{columns} "
                f"FROM {raw}.{quote_identifier(table.name)}"
            )
        ).all()
    assert rows
    for row in rows:
        assert duplicate_row_hash([str(v) for v in row[1:]]) == row[0]


@pytest.mark.parametrize("copies", [1, 3, 1500])
def test_duplicate_check_finds_a_removed_copy_that_is_still_staged(
    staged: Engine, settings: Settings, copies: int
) -> None:
    """Only the LAST removed copy is staged: every array element must be inspected,

    also beyond the servers' default limit of 1000 recursion steps.
    """
    _, stg = _names(settings)
    check = next(
        c
        for c in staging_checks()
        if c.check_id == "staging.geolocation.duplicate_groups_consistent"
    )
    with staged.connect() as conn:
        assert run_check(conn, check, settings.db).violations == 0
        survivor, still_staged = conn.execute(
            text(
                f"SELECT g._record_number FROM {stg}.geolocation AS g WHERE NOT EXISTS (SELECT 1 "
                f"FROM {stg}.duplicate_groups AS d WHERE d.table_name = 'geolocation' "
                "AND d.survivor_record_number = g._record_number) ORDER BY 1 LIMIT 2"
            )
        ).scalars()
        numbers = [*range(90_000_001, 90_000_000 + copies), still_staged]
        assert len(numbers) == copies
        conn.execute(
            text(
                f"INSERT INTO {stg}.duplicate_groups (run_id, table_name, raw_load_id, "
                "source_file, row_hash, copies_in_source, copies_removed, survivor_record_number, "
                "removed_record_numbers) VALUES (1, 'geolocation', 1, 'SYNTHETIC', :h, :c + 1, "
                ":c, :s, :n)"
            ),
            {"h": "f" * 64, "c": copies, "s": survivor, "n": json.dumps(numbers)},
        )
        result = run_check(conn, check, settings.db)
        conn.rollback()
    assert (result.violations, result.status) == (1, "failed")


# One statement per CHECK constraint in sql/staging/01_staging_tables.sql that breaks it.
CHECK_VIOLATIONS = {
    "ck_geolocation_zip": "geolocation SET geolocation_zip_code_prefix = '12a45'",
    "ck_geolocation_lat": "geolocation SET geolocation_lat = 90.5",
    "ck_geolocation_lng": "geolocation SET geolocation_lng = -180.5",
    "ck_customers_zip": "customers SET customer_zip_code_prefix = '1234'",
    "ck_sellers_zip": "sellers SET seller_zip_code_prefix = 'ABCDE'",
    "ck_order_items_price": "order_items SET price = -0.01",
    "ck_order_items_freight": "order_items SET freight_value = -0.01",
    "ck_order_payments_value": "order_payments SET payment_value = -0.01",
    "ck_order_reviews_score": "order_reviews SET review_score = 6",
    "ck_record_issues_origin": "record_issues SET source_table = 'elsewhere', "
    "record_origin = 'source'",
    "ck_duplicate_groups_copies": "duplicate_groups SET copies_in_source = copies_removed",
}


def test_every_declared_check_constraint_exists(staged: Engine, settings: Settings) -> None:
    ddl = settings.project_root / "sql" / "staging" / "01_staging_tables.sql"
    declared = re.findall(r"CONSTRAINT (\w+) CHECK", ddl.read_text(encoding="utf-8"))
    assert sorted(declared) == sorted(CHECK_VIOLATIONS)
    with staged.connect() as conn:
        ignored = ignored_checks(conn, settings.db, ddl)
    assert ignored == [], "on TiDB, set tidb_enable_check_constraint = ON"


@pytest.mark.parametrize("name", CHECK_VIOLATIONS)
def test_check_constraint_is_enforced(staged: Engine, settings: Settings, name: str) -> None:
    _, stg = _names(settings)
    with staged.connect() as conn:
        with pytest.raises(DBAPIError, match=name) as info:
            conn.execute(text(f"UPDATE {stg}.{CHECK_VIOLATIONS[name]}"))
        conn.rollback()
    assert error_code(info.value) == 3819  # check constraint violated


def test_staging_run_replaces_legacy_record_issues_table(
    staged: Engine, settings: Settings
) -> None:
    """Migration: an old-layout record_issues / missing duplicate_groups is rebuilt."""
    _, stg = _names(settings)
    with staged.begin() as conn:
        conn.execute(text(f"DROP TABLE {stg}.record_issues"))
        conn.execute(text(f"DROP TABLE {stg}.duplicate_groups"))
        conn.execute(text(LEGACY_RECORD_ISSUES.format(stg=stg)))
        conn.execute(
            text(
                f"INSERT INTO {stg}.record_issues (run_id, table_name, record_key, rule_id, "
                "severity, action) VALUES (0, 'orders', 'legacy', 'BLANK_TO_NULL', 'info', 'x')"
            )
        )
    result = run_staging(staged, settings.db, settings.project_root)
    with staged.connect() as conn:
        columns = set(
            conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = :s AND table_name = 'record_issues'"
                ),
                {"s": settings.db.staging_schema},
            ).scalars()
        )
        legacy = conn.execute(
            text(f"SELECT COUNT(*) FROM {stg}.record_issues WHERE record_key = 'legacy'")
        ).scalar_one()
        issues = conn.execute(
            text(f"SELECT COUNT(*) FROM {stg}.record_issues WHERE run_id = :r"),
            {"r": result.run_id},
        ).scalar_one()
        groups = conn.execute(text(f"SELECT COUNT(*) FROM {stg}.duplicate_groups")).scalar_one()
    assert {
        "record_origin",
        "source_table",
        "raw_load_id",
        "source_file",
        "source_record_number",
        "description",
    } <= columns
    assert legacy == 0
    assert issues == result.issues > 0
    assert groups > 0
