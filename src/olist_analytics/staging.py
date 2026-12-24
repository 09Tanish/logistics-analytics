"""Build the staging layer from the latest successful raw loads.

Steps:

1. Find the latest successful raw ``load_id`` of every table (all nine are
   required) and check they are all synthetic or all real.
2. Read those raw rows exactly as loaded and apply the cleaning rules in
   :mod:`olist_analytics.cleaning`.
3. Rebuild the staging tables (``sql/staging/01_staging_tables.sql``) and
   insert the typed data parents-first, so foreign keys are enforced by MySQL.
4. Record the run in ``staging_run_log``, row-count reconciliation in
   ``staging_table_stats``, rule counts in ``cleaning_audit``, flagged records
   in ``record_issues`` and unloadable records in ``quarantine``.

The raw layer is only ever read.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import Connection, Engine, text

from olist_analytics.cleaning import SPECS, Issue, StagingBuild, build_staging, raw_frame
from olist_analytics.config import DatabaseSettings
from olist_analytics.db import bulk_insert, quote_identifier, run_sql_file
from olist_analytics.ingestion import latest_successful_loads, sql_dir
from olist_analytics.logging_utils import get_logger
from olist_analytics.schemas import ALL_TABLES, TABLES_BY_NAME

log = get_logger(__name__)


class StagingError(RuntimeError):
    """Raised when the staging layer cannot be built."""


@dataclass(frozen=True, slots=True)
class StagingTableStats:
    table: str
    raw_load_id: int
    raw_rows: int
    exact_duplicates_removed: int
    quarantined_rows: int
    staged_rows: int


@dataclass(frozen=True, slots=True)
class StagingRunResult:
    run_id: int
    is_synthetic: bool
    stats: tuple[StagingTableStats, ...]
    issues: int
    quarantined: int


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def init_staging_audit(engine: Engine, db: DatabaseSettings, project_root: Path) -> None:
    """Create the persistent staging audit / DQ history tables (idempotent)."""
    with engine.begin() as conn:
        run_sql_file(conn, sql_dir(project_root) / "staging" / "00_staging_audit.sql", db)


def to_db_value(value: Any) -> Any:
    """Convert pandas/numpy scalars to plain Python values for the DB driver."""
    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return None if math.isnan(value) else float(value)
    if isinstance(value, np.bool_):
        return int(value)
    return value


def frame_rows(
    frame: pd.DataFrame, columns: Sequence[str], date_columns: frozenset[str] = frozenset()
) -> Iterator[tuple[Any, ...]]:
    """Yield DB-ready tuples; ``date_columns`` are sent as ``datetime.date``."""
    for row in frame[list(columns)].itertuples(index=False, name=None):
        values = []
        for name, value in zip(columns, row, strict=True):
            converted = to_db_value(value)
            if name in date_columns and isinstance(converted, datetime):
                converted = converted.date()
            values.append(converted)
        yield tuple(values)


def _read_raw(
    conn: Connection, db: DatabaseSettings, loads: dict[str, int]
) -> dict[str, pd.DataFrame]:
    frames: dict[str, pd.DataFrame] = {}
    for table in ALL_TABLES:
        columns = ", ".join(quote_identifier(c) for c in table.column_names)
        result = conn.execute(
            text(
                f"SELECT `_record_number`, {columns} "  # noqa: S608
                f"FROM {quote_identifier(db.raw_schema)}.{quote_identifier(table.name)} "
                "WHERE `_load_id` = :load_id ORDER BY `_record_number`"
            ),
            {"load_id": loads[table.name]},
        )
        rows = result.all()
        frames[table.name] = raw_frame(
            table, (int(r[0]) for r in rows), (tuple(r[1:]) for r in rows)
        )
    return frames


def _load_is_synthetic(conn: Connection, db: DatabaseSettings, load_ids: list[int]) -> bool:
    log_table = f"{quote_identifier(db.raw_schema)}.etl_load_log"
    placeholders = ", ".join(f":id{i}" for i in range(len(load_ids)))
    rows = conn.execute(
        text(f"SELECT DISTINCT is_synthetic FROM {log_table} WHERE load_id IN ({placeholders})"),  # noqa: S608
        {f"id{i}": v for i, v in enumerate(load_ids)},
    ).all()
    kinds = {bool(r[0]) for r in rows}
    if len(kinds) != 1:
        raise StagingError("Latest raw loads mix synthetic and real data; refusing to stage.")
    return kinds.pop()


def _write_tables(conn: Connection, db: DatabaseSettings, build: StagingBuild) -> None:
    schema = db.staging_schema
    for table in ALL_TABLES:
        clean = build.tables[table.name]
        frame = clean.frame
        columns = list(frame.columns)
        date_columns = frozenset(SPECS[table.name].date_only)
        inserted = bulk_insert(
            conn, f"{schema}.{table.name}", columns, frame_rows(frame, columns, date_columns)
        )
        log.info("%-22s staged %8d rows", table.name, inserted)
        if table.name == "geolocation":
            zips = build.zip_locations
            bulk_insert(
                conn,
                f"{schema}.zip_code_locations",
                list(zips.columns),
                frame_rows(zips, list(zips.columns)),
            )


def _require_record_number(issue: Issue) -> int:
    if issue.record_number is None:  # pragma: no cover - guarded by the cleaning tests
        raise StagingError(f"Issue without a source record number: {issue}")
    return issue.record_number


def _write_audit(
    conn: Connection,
    db: DatabaseSettings,
    run_id: int,
    build: StagingBuild,
    loads: dict[str, int],
) -> tuple[StagingTableStats, ...]:
    schema = db.staging_schema
    bulk_insert(
        conn,
        f"{schema}.record_issues",
        (
            "run_id",
            "table_name",
            "record_key",
            "column_name",
            "rule_id",
            "severity",
            "observed_value",
            "action",
            "record_origin",
            "source_table",
            "raw_load_id",
            "source_file",
            "source_record_number",
            "description",
        ),
        (
            (
                run_id,
                i.table,
                i.record_key,
                i.column,
                i.rule_id,
                i.severity,
                i.observed_value,
                i.action,
                i.origin,
                i.traced_table,
                loads[i.traced_table],
                TABLES_BY_NAME[i.traced_table].file_name,
                _require_record_number(i),
                i.description,
            )
            for i in build.issues
        ),
    )
    bulk_insert(
        conn,
        f"{schema}.quarantine",
        (
            "run_id",
            "table_name",
            "raw_load_id",
            "record_number",
            "rule_id",
            "reason",
            "record_json",
        ),
        (
            (run_id, q.table, loads[q.table], q.record_number, q.rule_id, q.reason, q.record_json)
            for q in build.quarantine
        ),
    )
    bulk_insert(
        conn,
        f"{schema}.duplicate_groups",
        (
            "run_id",
            "table_name",
            "raw_load_id",
            "source_file",
            "row_hash",
            "copies_in_source",
            "copies_removed",
            "survivor_record_number",
            "removed_record_numbers",
        ),
        (
            (
                run_id,
                g.table,
                loads[g.table],
                TABLES_BY_NAME[g.table].file_name,
                g.row_hash,
                g.copies_removed + 1,
                g.copies_removed,
                g.survivor_record_number,
                json.dumps(list(g.removed_record_numbers)),
            )
            for g in build.duplicate_groups
        ),
    )
    bulk_insert(
        conn,
        f"{schema}.cleaning_audit",
        ("run_id", "table_name", "rule_id", "rows_affected"),
        ((run_id, a.table, a.rule_id, a.rows_affected) for a in build.audit_entries),
    )
    stats = tuple(
        StagingTableStats(
            table=name,
            raw_load_id=loads[name],
            raw_rows=clean.rows_in,
            exact_duplicates_removed=clean.exact_duplicates_removed,
            quarantined_rows=len(clean.quarantine),
            # Supplemental category rows are added by the pipeline, not read from raw.
            staged_rows=int(
                clean.frame["_record_number"].notna().sum()
                if name == "category_translation"
                else len(clean.frame)
            ),
        )
        for name, clean in build.tables.items()
    )
    bulk_insert(
        conn,
        f"{schema}.staging_table_stats",
        (
            "run_id",
            "table_name",
            "raw_load_id",
            "raw_rows",
            "exact_duplicates_removed",
            "quarantined_rows",
            "staged_rows",
        ),
        (
            (
                run_id,
                s.table,
                s.raw_load_id,
                s.raw_rows,
                s.exact_duplicates_removed,
                s.quarantined_rows,
                s.staged_rows,
            )
            for s in stats
        ),
    )
    return stats


def ignored_checks(conn: Connection, db: DatabaseSettings, ddl_path: Path) -> list[str]:
    """CHECK constraints declared in ``ddl_path`` that the server did not create."""
    declared = set(re.findall(r"CONSTRAINT (\w+) CHECK", ddl_path.read_text(encoding="utf-8")))
    created = conn.execute(
        text(
            "SELECT constraint_name FROM information_schema.check_constraints "
            "WHERE constraint_schema = :s"
        ),
        {"s": db.staging_schema},
    ).scalars()
    return sorted(declared - {str(name) for name in created})


def warn_about_ignored_checks(conn: Connection, db: DatabaseSettings, ddl_path: Path) -> None:
    """TiDB accepts CHECK constraints but drops them unless told otherwise; say so."""
    ignored = ignored_checks(conn, db, ddl_path)
    if ignored:
        log.warning(
            "The server ignored %d CHECK constraints: %s. On TiDB, an administrator can enforce "
            "them with SET GLOBAL tidb_enable_check_constraint = ON.",
            len(ignored),
            ", ".join(ignored),
        )


def run_staging(engine: Engine, db: DatabaseSettings, project_root: Path) -> StagingRunResult:
    """Rebuild the staging layer from the latest raw loads (see module docstring)."""
    init_staging_audit(engine, db, project_root)
    with engine.connect() as conn:
        loads = latest_successful_loads(conn, db)
        missing = [t.name for t in ALL_TABLES if t.name not in loads]
        if missing:
            raise StagingError(f"No successful raw load for: {missing}. Run ingestion first.")
        synthetic = _load_is_synthetic(conn, db, list(loads.values()))

    ddl_path = sql_dir(project_root) / "staging" / "01_staging_tables.sql"
    run_log = f"{quote_identifier(db.staging_schema)}.staging_run_log"
    with engine.begin() as conn:
        run_id_raw = conn.execute(
            text(
                f"INSERT INTO {run_log} (is_synthetic, raw_load_ids, status, started_at_utc) "  # noqa: S608
                "VALUES (:syn, :ids, 'running', :start)"
            ),
            {"syn": int(synthetic), "ids": json.dumps(loads, sort_keys=True), "start": _utcnow()},
        ).lastrowid
    if run_id_raw is None:  # pragma: no cover
        raise StagingError("MySQL did not return a run_id")
    run_id = int(run_id_raw)
    log.info("Staging run %d (%s data)", run_id, "SYNTHETIC" if synthetic else "real")

    try:
        with engine.connect() as conn:
            raw = _read_raw(conn, db, loads)
        build = build_staging(raw)
        # DDL causes implicit commits in MySQL: the rebuild is not one
        # transaction. A failed run is marked 'failed' and is simply re-run.
        with engine.begin() as conn:
            run_sql_file(conn, ddl_path, db)
            warn_about_ignored_checks(conn, db, ddl_path)
        with engine.begin() as conn:
            _write_tables(conn, db, build)
            stats = _write_audit(conn, db, run_id, build, loads)
            conn.execute(
                text(
                    f"UPDATE {run_log} SET status = 'succeeded', finished_at_utc = :t "  # noqa: S608
                    "WHERE run_id = :id"
                ),
                {"t": _utcnow(), "id": run_id},
            )
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(
                text(
                    f"UPDATE {run_log} SET status = 'failed', message = :msg, "  # noqa: S608
                    "finished_at_utc = :t WHERE run_id = :id"
                ),
                {"msg": f"{type(exc).__name__}: {exc}"[:1000], "t": _utcnow(), "id": run_id},
            )
        log.error("Staging run %d FAILED: %s", run_id, exc)
        raise StagingError(f"Staging run {run_id} failed: {exc}") from exc

    log.info(
        "Staging run %d succeeded: %d issues logged, %d records quarantined",
        run_id,
        len(build.issues),
        len(build.quarantine),
    )
    return StagingRunResult(run_id, synthetic, stats, len(build.issues), len(build.quarantine))
