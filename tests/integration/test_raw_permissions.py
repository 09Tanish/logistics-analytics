"""Raw-layer immutability: the pipeline user may only SELECT and INSERT raw rows.

Runs against the real MySQL server. Statements against the REAL raw schema
are limited to privilege lookups and probes that cannot change data even if
they were (wrongly) allowed: ``UPDATE / DELETE ... WHERE 1 = 0`` inside a
transaction that is rolled back. Destructive attempts (real UPDATE, DELETE,
TRUNCATE, ALTER) are made only in the disposable ``olist_test_raw`` schema.

The one exception needs an explicit ``OLIST_DISPOSABLE_DB=1`` (set by CI, never
on a developer's machine): it attempts every destructive statement against a
throwaway server's ``olist_raw``, which has the production grants.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from olist_analytics.admin import AdminError, admin_settings, check_raw_permissions
from olist_analytics.config import LAYERS, Settings, load_settings
from olist_analytics.db import is_access_denied, make_engine, quote_identifier
from olist_analytics.ddl import RAW_COLLATION, all_raw_table_ddl
from olist_analytics.ingestion import (
    IngestionError,
    ingest_directory,
    init_raw_layer,
    migrate_raw_layer,
)
from olist_analytics.schemas import ALL_TABLES

pytestmark = pytest.mark.integration

TEST_PREFIX = "olist_test"


@pytest.fixture(scope="module")
def real_settings() -> Settings:
    loaded = load_settings()
    if not loaded.db.has_usable_password:
        pytest.skip("OLIST_DB_PASSWORD not configured; MySQL integration tests skipped.")
    return loaded


@pytest.fixture(scope="module")
def test_settings(real_settings: Settings) -> Settings:
    return replace(real_settings, db=real_settings.db.with_schema_prefix(TEST_PREFIX))


def _engine(settings: Settings) -> Iterator[Engine]:
    eng = make_engine(settings)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"MySQL not reachable: {exc.orig}")
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def real_engine(real_settings: Settings) -> Iterator[Engine]:
    yield from _engine(real_settings)


@pytest.fixture(scope="module")
def test_engine(test_settings: Settings) -> Iterator[Engine]:
    yield from _engine(test_settings)


def _real_raw_ready(engine: Engine, settings: Settings) -> None:
    with engine.connect() as conn:
        found = conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_schema = :s AND table_name = 'etl_load_log'"
            ),
            {"s": settings.db.raw_schema},
        ).scalar_one()
    if not found:
        pytest.skip("The real raw layer has not been created yet (run olist-admin migrate).")


def _reset_test_schemas(engine: Engine, settings: Settings) -> None:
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


def _assert_denied(engine: Engine, statement: str) -> None:
    with pytest.raises(DBAPIError) as info, engine.begin() as conn:
        conn.execute(text(statement))
    assert is_access_denied(info.value), f"{statement}: {info.value}"


def _contents(engine: Engine, *tables: str) -> list[list[str]]:
    """Every row of every table, in a stable order (CHECKSUM TABLE is MySQL-only)."""
    with engine.connect() as conn:
        return [
            sorted(repr(tuple(row)) for row in conn.execute(text(f"SELECT * FROM {table}")))
            for table in tables
        ]


# --------------------------------------------------------------------- real raw


def test_real_raw_grants_are_select_and_insert_only(
    real_engine: Engine, real_settings: Settings
) -> None:
    _real_raw_ready(real_engine, real_settings)
    report = check_raw_permissions(real_engine, real_settings.db, test_schema=False)
    assert report.granted == {"SELECT", "INSERT"}, report
    assert report.ok, report


def test_real_raw_update_and_delete_are_denied(
    real_engine: Engine, real_settings: Settings
) -> None:
    """Probe every raw table; ``WHERE 1 = 0`` keeps the probes harmless."""
    _real_raw_ready(real_engine, real_settings)
    raw = quote_identifier(real_settings.db.raw_schema)
    with real_engine.connect() as conn:
        # One existing column per table: TiDB resolves names before privileges.
        columns = {
            str(table): quote_identifier(str(column))
            for table, column in conn.execute(
                text(
                    "SELECT table_name, MIN(column_name) FROM information_schema.columns "
                    "WHERE table_schema = :s GROUP BY table_name"
                ),
                {"s": real_settings.db.raw_schema},
            )
        }
    assert {"etl_load_log", "etl_load_rejects"} | {t.name for t in ALL_TABLES} <= set(columns)
    for table, column in columns.items():
        target = f"{raw}.{quote_identifier(table)}"
        _assert_denied(real_engine, f"UPDATE {target} SET {column} = {column} WHERE 1 = 0")
        _assert_denied(real_engine, f"DELETE FROM {target} WHERE 1 = 0")


def test_init_on_ready_real_raw_runs_no_ddl(real_engine: Engine, real_settings: Settings) -> None:
    """The pipeline user can still start the pipeline on the real raw layer."""
    _real_raw_ready(real_engine, real_settings)
    init_raw_layer(real_engine, real_settings.db, real_settings.project_root)


def test_production_grants_block_every_destructive_statement(
    real_engine: Engine, real_settings: Settings
) -> None:
    """Really attempts to change stored rows, so it only runs on a throwaway server."""
    if os.environ.get("OLIST_DISPOSABLE_DB") != "1":
        pytest.skip("OLIST_DISPOSABLE_DB is not 1: never attempted on a server with real data.")
    assert real_settings.db.host in {"127.0.0.1", "localhost", "::1"}
    with real_engine.connect() as conn:
        marker = conn.execute(
            text(
                "SELECT COUNT(*) FROM information_schema.schemata "
                "WHERE schema_name = 'olist_disposable'"
            )
        ).scalar_one()
    assert marker == 1, "not provisioned by scripts/ci/provision_database.py; refusing to continue"
    raw = quote_identifier(real_settings.db.raw_schema)
    log_table, sellers = f"{raw}.etl_load_log", f"{raw}.sellers"
    with real_engine.begin() as conn:
        real_loads = conn.execute(text(f"SELECT COUNT(*) FROM {log_table} WHERE is_synthetic = 0"))
        assert real_loads.scalar_one() == 0, "olist_raw holds real data; refusing to continue"
        # Logged as failed: a succeeded synthetic load would block real loads for good.
        load_id = conn.execute(
            text(
                f"INSERT INTO {log_table} (table_name, file_name, file_sha256, file_size_bytes, "
                "is_synthetic, rows_read, rows_loaded, rows_rejected, status, message, "
                "started_at_utc, finished_at_utc) VALUES ('sellers', 'SYNTHETIC.csv', "
                f"'{'0' * 64}', 1, 1, 1, 1, 0, 'failed', 'SYNTHETIC permission test', "
                "UTC_TIMESTAMP(), UTC_TIMESTAMP())"
            )
        ).lastrowid
        row = f"('SYNTHETIC', '01001', 'sao paulo', 'SP', {load_id}, 1)"
        columns = (
            "(seller_id, seller_zip_code_prefix, seller_city, seller_state, "
            "_load_id, _record_number)"
        )
        conn.execute(text(f"INSERT INTO {sellers} {columns} VALUES {row}"))

    before = _contents(real_engine, log_table, sellers)
    assert all(before)
    for statement in (
        f"UPDATE {sellers} SET seller_city = 'changed'",
        f"UPDATE {log_table} SET status = 'succeeded'",
        f"DELETE FROM {sellers}",
        f"DELETE FROM {log_table}",
        f"REPLACE INTO {sellers} {columns} VALUES {row}",
        f"INSERT INTO {sellers} {columns} VALUES {row} "
        "ON DUPLICATE KEY UPDATE seller_city = 'changed'",
        f"TRUNCATE TABLE {sellers}",
        f"DROP TABLE {sellers}",
        f"ALTER TABLE {sellers} DROP COLUMN seller_city",
        f"RENAME TABLE {sellers} TO {raw}.sellers_moved",
        f"CREATE INDEX ix_city ON {sellers} (seller_city)",
        f"CREATE TABLE {raw}.extra (id INT)",
        f"CREATE VIEW {raw}.extra AS SELECT 1 AS one",
        f"DROP DATABASE {raw}",
        f"GRANT UPDATE ON {raw}.* TO CURRENT_USER()",
    ):
        _assert_denied(real_engine, statement)
    assert _contents(real_engine, log_table, sellers) == before


# --------------------------------------------------------------------- test raw


def test_ingestion_works_insert_only_but_raw_rows_cannot_change(
    test_engine: Engine, test_settings: Settings, sample_dir: Path
) -> None:
    _reset_test_schemas(test_engine, test_settings)
    init_raw_layer(test_engine, test_settings.db, test_settings.project_root)
    results = ingest_directory(test_engine, test_settings.db, sample_dir, allow_synthetic=True)
    assert all(r.status == "succeeded" for r in results)
    # A second run only appends "skipped" audit rows.
    again = ingest_directory(test_engine, test_settings.db, sample_dir, allow_synthetic=True)
    assert all(r.status == "skipped" for r in again)

    raw = quote_identifier(test_settings.db.raw_schema)
    before = _contents(test_engine, f"{raw}.sellers", f"{raw}.etl_load_log")
    assert [len(rows) for rows in before] == [25, 2 * len(ALL_TABLES)]

    _assert_denied(test_engine, f"UPDATE {raw}.sellers SET seller_city = 'changed'")
    _assert_denied(test_engine, f"DELETE FROM {raw}.sellers")
    _assert_denied(test_engine, f"UPDATE {raw}.etl_load_log SET status = 'failed'")
    _assert_denied(test_engine, f"DELETE FROM {raw}.etl_load_log")
    _assert_denied(test_engine, f"ALTER TABLE {raw}.sellers ADD COLUMN extra INT")
    _assert_denied(test_engine, f"CREATE INDEX ix_city ON {raw}.sellers (seller_city)")

    assert _contents(test_engine, f"{raw}.sellers", f"{raw}.etl_load_log") == before
    report = check_raw_permissions(test_engine, test_settings.db, test_schema=True)
    assert report.ok, report


def test_legacy_collation_needs_the_administrator(
    test_engine: Engine, test_settings: Settings
) -> None:
    _reset_test_schemas(test_engine, test_settings)
    init_raw_layer(test_engine, test_settings.db, test_settings.project_root)
    raw = quote_identifier(test_settings.db.raw_schema)
    legacy = next(s for s in all_raw_table_ddl(test_settings.db.raw_schema) if ".`sellers`" in s)
    with test_engine.begin() as conn:  # an old-style table, recreated as the test user
        conn.execute(text(f"DROP TABLE {raw}.sellers"))
        conn.execute(text(legacy.replace(RAW_COLLATION, "utf8mb4_0900_ai_ci")))

    with pytest.raises(IngestionError, match="olist-admin migrate"):
        init_raw_layer(test_engine, test_settings.db, test_settings.project_root)

    try:
        admin = admin_settings(test_settings, prompt=False)
    except AdminError:
        pytest.skip("OLIST_DB_ADMIN_PASSWORD not configured; admin migration not tested.")
    admin_engine = make_engine(admin)
    try:
        migrate_raw_layer(admin_engine, admin.db, admin.project_root)
    finally:
        admin_engine.dispose()
    with test_engine.connect() as conn:
        collation = conn.execute(
            text(
                "SELECT table_collation FROM information_schema.tables "
                "WHERE table_schema = :s AND table_name = 'sellers'"
            ),
            {"s": test_settings.db.raw_schema},
        ).scalar_one()
    assert collation == RAW_COLLATION
    init_raw_layer(test_engine, test_settings.db, test_settings.project_root)  # now a no-op
