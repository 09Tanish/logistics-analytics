"""Export the KPI views of the SYNTHETIC sample, but only from a run that passed.

Two accounts take part, and both only read:

* the pipeline account looks into the audit tables of the staging schema: which
  run is the latest, is its data synthetic, and did every check run on it
  without a failure;
* the read-only account (``OLIST_DB_BI_USER``) reads the KPIs and the orders behind
  them. It cannot see the staging schema. Every value on the dashboard comes through it.

The dashboard lets its readers choose a range of months but does not calculate. The
export therefore holds the KPIs of every range (see :mod:`olist_analytics.kpi_ranges`).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from itertools import combinations_with_replacement
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, CursorResult, Engine, text

from olist_analytics.admin import TEST_PREFIX
from olist_analytics.config import DatabaseSettings, Settings, env_values
from olist_analytics.db import quote_identifier
from olist_analytics.kpi_ranges import range_queries
from olist_analytics.quality import all_checks, dataset_label
from olist_analytics.warehouse import DETAIL_VIEWS, KPI_VIEWS

DEFAULT_BI_USER = "olist_bi"
LOAD_SAMPLE = f"Load the sample: olist-pipeline run --sample --schema-prefix {TEST_PREFIX}"


class ExportError(RuntimeError):
    """The KPIs must not, or cannot, be exported."""


@dataclass(frozen=True, slots=True)
class CheckedRun:
    """A pipeline run whose data-quality checks all ran and none failed."""

    staging_run_id: int
    dq_run_id: int
    total: int
    passed: int
    warnings: int
    finished_at_utc: datetime
    is_synthetic: bool = True


def bi_settings(settings: Settings, environ: Mapping[str, str] | None = None) -> Settings:
    """Copy of ``settings`` that connects as the read-only account.

    Reads ``OLIST_DB_BI_USER`` (default ``olist_bi``) and ``OLIST_DB_BI_PASSWORD``
    from the environment, then ``.env``.
    """
    values = env_values(settings.project_root / ".env", environ)
    user = values.get("OLIST_DB_BI_USER", "").strip() or DEFAULT_BI_USER
    db = replace(settings.db, user=user, password=values.get("OLIST_DB_BI_PASSWORD", ""))
    if not db.has_usable_password:
        raise ExportError(
            "OLIST_DB_BI_PASSWORD is not set. Create the read-only account with "
            "config/mysql/create_bi_user.example.sql and set its password in .env."
        )
    if user == settings.db.user:
        raise ExportError(f"The read-only account must differ from the pipeline user {user!r}.")
    return replace(settings, db=db)


def checked_run(
    conn: Connection, db: DatabaseSettings, *, synthetic_only: bool = True
) -> CheckedRun:
    """The latest pipeline run, if its KPIs may be shown.

    ``synthetic_only=False`` also accepts original data, for reports that stay on this
    computer.

    Raises:
        ExportError: the latest run did not finish, its data is not synthetic, or
            its data-quality checks are missing, incomplete or failed.
    """
    staging = quote_identifier(db.staging_schema)
    run = conn.execute(
        text(
            f"SELECT run_id, is_synthetic, status FROM {staging}.staging_run_log "  # noqa: S608
            "ORDER BY run_id DESC LIMIT 1"
        )
    ).first()
    if run is None:
        raise ExportError(f"{db.staging_schema} holds no data. {LOAD_SAMPLE}")
    if run.status != "succeeded":
        raise ExportError(f"The latest staging run has not succeeded (status: {run.status}).")
    if synthetic_only and run.is_synthetic != 1:
        raise ExportError(
            f"{db.staging_schema} does not hold synthetic data. "
            "The dashboard only ever shows the synthetic sample."
        )
    checks = conn.execute(
        text(
            "SELECT dq_run_id, staging_run_id, total_checks, passed, failed, "  # noqa: S608
            f"warnings, finished_at_utc FROM {staging}.dq_run_log "
            "ORDER BY dq_run_id DESC LIMIT 1"
        )
    ).first()
    if checks is None or checks.staging_run_id != run.run_id:
        raise ExportError(
            f"The latest data in {db.staging_schema} has not been checked. "
            f"Run: olist-pipeline quality (for the sample with --schema-prefix {TEST_PREFIX})"
        )
    if checks.total_checks != len(all_checks()):
        raise ExportError(f"{checks.total_checks} of {len(all_checks())} data-quality checks ran.")
    if checks.failed:
        raise ExportError(f"Failed data-quality checks: {checks.failed}. See the report.")
    return CheckedRun(
        run.run_id,
        checks.dq_run_id,
        checks.total_checks,
        checks.passed,
        checks.warnings,
        checks.finished_at_utc,
        run.is_synthetic == 1,
    )


def export_kpis(
    pipeline: Engine, bi: Engine, db: DatabaseSettings, project_root: Path
) -> dict[str, Any]:
    """The KPIs, the orders behind them, the run time and the check results, ready for JSON.

    Raises:
        ExportError: see :func:`checked_run`, or the data changed meanwhile.
    """
    with pipeline.connect() as conn:
        run = checked_run(conn, db)
        warnings = _warnings(conn, db, run)
    with bi.connect() as conn:
        database = _database_name(str(conn.execute(text("SELECT VERSION()")).scalar_one()))
        kpis = {view: _named(_read(conn, db, view)) for view in KPI_VIEWS}
        months = sorted(row["calendar_month"] for row in kpis["kpi_by_month"])
        ranges = {
            view: _ranges(conn, query, months)
            for view, query in range_queries(project_root, db).items()
        }
        details = {view: _read(conn, db, view) for view in DETAIL_VIEWS}
    with pipeline.connect() as conn:
        if checked_run(conn, db) != run:
            raise ExportError("Another pipeline run finished during the export. Try again.")
    return {
        "dataset": dataset_label(True),
        "run_finished_at_utc": run.finished_at_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "database": database,
        "checks": {
            "total": run.total,
            "passed": run.passed,
            "failed": 0,
            "warnings": run.warnings,
        },
        "warnings": warnings,
        "kpis": kpis,
        "ranges": ranges,
        "details": details,
    }


def _warnings(conn: Connection, db: DatabaseSettings, run: CheckedRun) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            "SELECT check_id, description, violations "  # noqa: S608
            f"FROM {quote_identifier(db.staging_schema)}.dq_check_results "
            "WHERE dq_run_id = :id AND status <> 'passed'"
        ),
        {"id": run.dq_run_id},
    ).mappings()
    return sorted((dict(row) for row in rows), key=lambda row: str(row["check_id"]))


def _read(conn: Connection, db: DatabaseSettings, view: str) -> dict[str, Any]:
    """All rows of a view."""
    target = f"{quote_identifier(db.warehouse_schema)}.{quote_identifier(view)}"
    return _table(conn.execute(text(f"SELECT * FROM {target}")))  # noqa: S608


def _ranges(conn: Connection, query: str, months: list[str]) -> dict[str, Any]:
    """The rows of a KPI view for every range of months, such as ``2017-01/2017-03``."""
    columns, rows = [], {}
    for first, last in combinations_with_replacement(months, 2):
        table = _table(conn.execute(text(query), {"first": first, "last": last}))
        columns, rows[f"{first}/{last}"] = table["columns"], table["rows"]
    return {"columns": columns, "rows": rows}


def _table(result: CursorResult[Any]) -> dict[str, Any]:
    """Column names and rows, sorted here because views have no order of their own."""
    columns = list(result.keys())
    rows = sorted(result, key=lambda row: [str(value) for value in row])
    return {"columns": columns, "rows": [[_json_value(value) for value in row] for row in rows]}


def _named(table: dict[str, Any]) -> list[dict[str, Any]]:
    """The rows of a table with the column names in each."""
    return [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]


def _json_value(value: object) -> object:
    """Dates as ISO text; decimals as numbers with the same digits."""
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value) if value.as_tuple().exponent else int(value)
    return value


def _database_name(version: str) -> str:
    """``MySQL 8.0`` or ``TiDB 8.5`` from the text that ``VERSION()`` returns."""
    tidb = re.search(r"TiDB-v(\d+\.\d+)", version)
    return f"TiDB {tidb[1]}" if tidb else f"MySQL {'.'.join(version.split('.')[:2])}"
