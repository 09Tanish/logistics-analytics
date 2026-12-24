"""Compare the KPI views of the SYNTHETIC sample with the committed report.

    python scripts/ci/verify_kpis.py [--label "TiDB 8.5"]    compare
    python scripts/ci/verify_kpis.py --write                 update the report

Reads the ``olist_test_*`` schemas, so load the sample first with
``olist-pipeline run --sample --schema-prefix olist_test`` (also after running
the integration tests, which empty these schemas). Every engine must return the
committed rows exactly: MySQL and TiDB therefore agree with each other. Use
``--write`` only after a deliberate change to a KPI.
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import sys
from dataclasses import replace
from pathlib import Path

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from olist_analytics.admin import TEST_PREFIX
from olist_analytics.config import ConfigError, DatabaseSettings, load_settings
from olist_analytics.db import error_code, make_engine, quote_identifier

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "docs" / "reports" / "kpi_report_synthetic.md"
VIEW_SQL = ROOT / "sql" / "warehouse" / "04_kpi_views.sql"
LOAD_SAMPLE = "Load the sample: olist-pipeline run --sample --schema-prefix olist_test"
NOT_LOADED = frozenset({1049, 1146})  # unknown database, no such table
HEADER = """\
# KPI report

**Dataset:** SYNTHETIC sample data (not real Olist data)

> ⚠️ These are the KPI views for the **synthetic** sample. The numbers describe
> randomly generated test data and say nothing about the real Olist business.
> [KPIS.md](../KPIS.md) defines every view and column.
"""


class KpiError(RuntimeError):
    """Raised when the KPI views cannot be reported safely."""


def kpi_views() -> list[str]:
    """Names of the KPI views, in the order of the SQL script."""
    return re.findall(r"VIEW \{\{warehouse\}\}\.(kpi_\w+) AS", VIEW_SQL.read_text("utf-8"))


def _table(columns: list[str], rows: list[list[str]]) -> list[str]:
    lines = [columns, ["---"] * len(columns), *rows]
    return [f"| {' | '.join(line)} |" for line in lines]


def render(conn: Connection, db: DatabaseSettings) -> str:
    """Markdown with the rows of every KPI view. Refuses data that is not synthetic."""
    synthetic = conn.execute(
        text(
            f"SELECT is_synthetic FROM {quote_identifier(db.staging_schema)}.staging_run_log "  # noqa: S608
            "WHERE status = 'succeeded' ORDER BY run_id DESC LIMIT 1"
        )
    ).scalar_one_or_none()
    if not synthetic:
        raise KpiError(f"{db.staging_schema} does not hold the synthetic sample. {LOAD_SAMPLE}")
    lines = [HEADER]
    for view in kpi_views():
        result = conn.execute(
            text(f"SELECT * FROM {quote_identifier(db.warehouse_schema)}.{view}")  # noqa: S608
        )
        columns = list(result.keys())
        # Sorted here because views have no order and collations differ between engines.
        rows = sorted(["" if v is None else str(v) for v in row] for row in result)
        if view == "kpi_overview":  # one wide row reads better as a list
            columns, rows = ["KPI", "Value"], [list(p) for p in zip(columns, *rows, strict=True)]
        lines += [f"## `{view}`", "", *_table(columns, rows), ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the KPI views of the synthetic sample.")
    parser.add_argument("--label", default="database", help="Engine name for the summary")
    parser.add_argument("--write", action="store_true", help="Update the committed report")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        settings = replace(settings, db=settings.db.with_schema_prefix(TEST_PREFIX))
        engine = make_engine(settings)
        try:
            with engine.connect() as conn:
                report = render(conn, settings.db)
        finally:
            engine.dispose()
    except (ConfigError, KpiError) as exc:
        print(f"verify_kpis: {exc}", file=sys.stderr)
        return 2
    except DBAPIError as exc:
        hint = f" {LOAD_SAMPLE}" if error_code(exc) in NOT_LOADED else ""
        print(f"verify_kpis: database error: {exc.orig}{hint}", file=sys.stderr)
        return 2
    if args.write:
        REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"Wrote {REPORT.name}")
        return 0
    expected = REPORT.read_text(encoding="utf-8")
    if report != expected:
        print(f"{args.label}: the KPIs differ from {REPORT.name}", file=sys.stderr)
        diff = difflib.unified_diff(
            expected.splitlines(), report.splitlines(), "committed", args.label, lineterm="", n=0
        )
        print("\n".join(list(diff)[:40]), file=sys.stderr)
        return 1
    line = (
        f"{args.label}: {len(kpi_views())} KPI views, identical to the committed report "
        "(synthetic data)"
    )
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
