"""Raw-layer immutability: the pipeline user may only SELECT and INSERT raw rows.

Runs against the real MySQL server. Statements against the REAL raw schema
are limited to privilege lookups and probes that cannot change data even if
they were (wrongly) allowed: ``UPDATE / DELETE ... WHERE 1 = 0`` inside a
transaction that is rolled back. Destructive attempts (real UPDATE, DELETE,
TRUNCATE, ALTER) are made only in the disposable ``olist_test_raw`` schema.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, OperationalError

from olist_analytics.admin import AdminError, admin_settings, check_raw_permissions
from olist_analytics.config import LAYERS, Settings, load_settings
from olist_analytics.db import make_engine, quote_identifier
from olist_analytics.ddl import RAW_COLLATION, all_raw_table_ddl
from olist_analytics.ingestion import (
    IngestionError,
    ingest_directory,
    init_raw_layer,
    migrate_raw_layer,
)

pytestmark = pytest.mark.integration

TEST_PREFIX = "olist_test"
DENIED = {1142, 1143, 1044}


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


def _error_code(exc: DBAPIError) -> int | None:
    return exc.orig.args[0] if exc.orig is not None and exc.orig.args else None


def _assert_denied(engine: Engine, statement: str) -> None:
    with pytest.raises(DBAPIError) as info, engine.begin() as conn:
        conn.execute(text(statement))
    assert _error_code(info.value) in DENIED, info.value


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
        tables = list(
            conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
                {"s": real_settings.db.raw_schema},
            ).scalars()
        )
    assert "etl_load_log" in tables
    for table in tables:
        target = f"{raw}.{quote_identifier(table)}"
        _assert_denied(real_engine, f"UPDATE {target} SET _load_id = _load_id WHERE 1 = 0")
        _assert_denied(real_engine, f"DELETE FROM {target} WHERE 1 = 0")


def test_init_on_ready_real_raw_runs_no_ddl(real_engine: Engine, real_settings: Settings) -> None:
    """The pipeline user can still start the pipeline on the real raw layer."""
    _real_raw_ready(real_engine, real_settings)
    init_raw_layer(real_engine, real_settings.db, real_settings.project_root)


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
    with test_engine.connect() as conn:
        before = conn.execute(text(f"CHECKSUM TABLE {raw}.sellers, {raw}.etl_load_log")).all()

    _assert_denied(test_engine, f"UPDATE {raw}.sellers SET seller_city = 'changed'")
    _assert_denied(test_engine, f"DELETE FROM {raw}.sellers")
    _assert_denied(test_engine, f"UPDATE {raw}.etl_load_log SET status = 'failed'")
    _assert_denied(test_engine, f"DELETE FROM {raw}.etl_load_log")
    _assert_denied(test_engine, f"ALTER TABLE {raw}.sellers ADD COLUMN extra INT")
    _assert_denied(test_engine, f"CREATE INDEX ix_city ON {raw}.sellers (seller_city)")

    with test_engine.connect() as conn:
        after = conn.execute(text(f"CHECKSUM TABLE {raw}.sellers, {raw}.etl_load_log")).all()
    assert before == after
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
