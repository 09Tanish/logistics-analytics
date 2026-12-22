"""Audit trail of the REAL staging run, recomputed from the real raw layer.

READ-ONLY: only SELECT statements run against the real schemas. Skipped
unless MySQL is configured and the latest real staging run includes the
audit tables (run ``olist-pipeline run`` on the original data first).
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from olist_analytics.config import Settings, load_settings
from olist_analytics.db import make_engine, quote_identifier
from olist_analytics.schemas import ALL_TABLES, TableSchema

pytestmark = [pytest.mark.integration, pytest.mark.real_data]


@pytest.fixture(scope="module")
def settings() -> Settings:
    loaded = load_settings()
    if not loaded.db.has_usable_password:
        pytest.skip("OLIST_DB_PASSWORD not configured.")
    return loaded


@pytest.fixture(scope="module")
def engine(settings: Settings) -> Iterator[Engine]:
    eng = make_engine(settings)
    try:
        with eng.connect() as conn:
            stg = settings.db.staging_schema
            present = set(
                conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
                    ),
                    {"s": stg},
                ).scalars()
            )
            if not {"duplicate_groups", "record_issues", "staging_run_log"} <= present:
                pytest.skip("No real staging run with the audit tables yet.")
            synthetic = conn.execute(
                text(
                    f"SELECT is_synthetic FROM {quote_identifier(stg)}.staging_run_log "
                    "WHERE status = 'succeeded' ORDER BY run_id DESC LIMIT 1"
                )
            ).scalar_one_or_none()
            if synthetic is None or synthetic:
                pytest.skip("The latest real-schema staging run is not on the original data.")
    except OperationalError as exc:
        pytest.skip(f"MySQL not reachable: {exc.orig}")
    yield eng
    eng.dispose()


def _q(settings: Settings) -> tuple[str, str]:
    return quote_identifier(settings.db.raw_schema), quote_identifier(settings.db.staging_schema)


@pytest.mark.parametrize("table", ALL_TABLES, ids=lambda t: t.name)
def test_real_issues_trace_to_exactly_one_raw_record(
    engine: Engine, settings: Settings, table: TableSchema
) -> None:
    raw, stg = _q(settings)
    with engine.connect() as conn:
        bad = conn.execute(
            text(
                "SELECT COUNT(*) FROM (SELECT i.issue_id, COUNT(r._record_number) AS n "
                f"FROM {stg}.record_issues AS i LEFT JOIN {raw}.{quote_identifier(table.name)} "
                "AS r ON r._load_id = i.raw_load_id AND r._record_number = i.source_record_number "
                "WHERE i.source_table = :t GROUP BY i.issue_id HAVING n <> 1) AS x"
            ),
            {"t": table.name},
        ).scalar_one()
    assert bad == 0


@pytest.mark.parametrize("table", ALL_TABLES, ids=lambda t: t.name)
def test_real_duplicate_groups_recomputed_from_raw(
    engine: Engine, settings: Settings, table: TableSchema
) -> None:
    raw, stg = _q(settings)
    columns = ", ".join(quote_identifier(c) for c in table.column_names)
    with engine.connect() as conn:
        stats = conn.execute(
            text(
                f"SELECT raw_load_id, exact_duplicates_removed FROM {stg}.staging_table_stats "
                f"WHERE table_name = :t AND run_id = (SELECT MAX(run_id) FROM "
                f"{stg}.staging_run_log WHERE status = 'succeeded')"
            ),
            {"t": table.name},
        ).one()
        expected = {
            str(h): (int(s), int(n))
            for h, s, n in conn.execute(
                text(
                    "SELECT SHA2(CAST(JSON_ARRAY("
                    f"{columns}) AS CHAR CHARACTER SET utf8mb4), 256) AS h, "
                    f"MIN(_record_number), COUNT(*) - 1 FROM {raw}.{quote_identifier(table.name)} "
                    "WHERE _load_id = :id GROUP BY h HAVING COUNT(*) > 1"
                ),
                {"id": stats.raw_load_id},
            )
        }
        actual = conn.execute(
            text(
                "SELECT row_hash, survivor_record_number, copies_removed, "
                f"removed_record_numbers, raw_load_id FROM {stg}.duplicate_groups "
                "WHERE table_name = :t"
            ),
            {"t": table.name},
        ).all()
    assert {r.row_hash: (r.survivor_record_number, r.copies_removed) for r in actual} == expected
    assert sum(n for _, n in expected.values()) == stats.exact_duplicates_removed
    for row in actual:
        removed = json.loads(row.removed_record_numbers)
        assert len(removed) == row.copies_removed
        assert removed == sorted(removed) and removed[0] > row.survivor_record_number
        assert row.raw_load_id == stats.raw_load_id
