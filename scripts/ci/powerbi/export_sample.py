"""Export the SYNTHETIC sample that the Power BI project is tested with.

    python scripts/ci/powerbi/export_sample.py sample.json

Writes one JSON file with every table and view that the Power BI model imports, and
every row of the ten KPI views. The read-only account reads them all, like Power BI
does. Refuses data that is not synthetic or has not passed its data-quality checks.

Load the sample first: ``olist-pipeline run --sample --schema-prefix olist_test``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from olist_analytics.admin import TEST_PREFIX
from olist_analytics.config import ConfigError, DatabaseSettings, load_settings
from olist_analytics.db import is_not_found, make_engine, quote_identifier
from olist_analytics.kpi_export import LOAD_SAMPLE, ExportError, bi_settings, checked_run
from olist_analytics.quality import dataset_label
from olist_analytics.warehouse import KPI_VIEWS

# What powerbi/olist.SemanticModel imports.
MODEL_TABLES = (
    "order_measures",
    "fact_orders",
    "fact_order_items",
    "fact_payments",
    "fact_reviews",
    "dim_customer",
    "dim_seller",
    "dim_product",
    "dim_date",
)
_INTEGERS = {"smallint", "mediumint", "int", "bigint"}
_TEXT = {"char", "varchar", "text", "mediumtext", "longtext"}


def column_type(data_type: str, column_type: str) -> str:
    """The type of a column in the JSON file, from its two descriptions in MySQL."""
    if data_type == "tinyint":  # tinyint(1) is MySQL's way to write true or false
        return "flag" if column_type.startswith("tinyint(1)") else "int"
    if data_type in _INTEGERS:
        return "int"
    if data_type in _TEXT:
        return "text"
    if data_type in {"decimal", "double", "date", "datetime"}:
        return data_type
    raise ExportError(f"Column type {column_type!r} is not supported")


def json_value(value: object) -> object:
    """Dates as ISO text and decimals as text, so that no digit is lost."""
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def read(conn: Connection, schema: str, name: str) -> dict[str, Any]:
    """Columns with types and all rows of a table or view, in a fixed order."""
    columns = [
        {"name": row[0], "type": column_type(row[1].lower(), row[2].lower())}
        for row in conn.execute(
            text(
                "SELECT column_name, data_type, column_type FROM information_schema.columns "
                "WHERE table_schema = :schema AND table_name = :name ORDER BY ordinal_position"
            ),
            {"schema": schema, "name": name},
        )
    ]
    if not columns:
        raise ExportError(f"{schema}.{name} does not exist. {LOAD_SAMPLE}")
    names = ", ".join(quote_identifier(column["name"]) for column in columns)
    target = f"{quote_identifier(schema)}.{quote_identifier(name)}"
    rows = [
        [json_value(value) for value in row]
        for row in conn.execute(text(f"SELECT {names} FROM {target}"))  # noqa: S608
    ]
    return {"columns": columns, "rows": sorted(rows, key=lambda row: [str(v) for v in row])}


def export(pipeline: Connection, bi: Connection, db: DatabaseSettings) -> dict[str, Any]:
    """Everything the tests need. Raises ``ExportError`` unless the data is synthetic."""
    if not db.warehouse_schema.startswith(f"{TEST_PREFIX}_"):
        raise ExportError(f"{db.warehouse_schema} is not a {TEST_PREFIX} schema")
    run = checked_run(pipeline, db)
    pipeline.rollback()  # the second look must not see the snapshot of the first
    sample = {
        "dataset": dataset_label(run.is_synthetic),
        "schema": db.warehouse_schema,
        "tables": {name: read(bi, db.warehouse_schema, name) for name in MODEL_TABLES},
        "kpis": {name: read(bi, db.warehouse_schema, name) for name in KPI_VIEWS},
    }
    if checked_run(pipeline, db) != run:
        raise ExportError("Another pipeline run finished during the export. Try again.")
    return sample


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export the synthetic sample for Power BI tests.")
    parser.add_argument("output", type=Path, help="JSON file to write")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        settings = replace(settings, db=settings.db.with_schema_prefix(TEST_PREFIX))
        pipeline, bi = make_engine(settings), make_engine(bi_settings(settings))
        try:
            with pipeline.connect() as app_conn, bi.connect() as bi_conn:
                sample = export(app_conn, bi_conn, settings.db)
        finally:
            pipeline.dispose()
            bi.dispose()
    except (ConfigError, ExportError) as exc:
        print(f"export_sample: {exc}", file=sys.stderr)
        return 2
    except DBAPIError as exc:
        hint = f" {LOAD_SAMPLE}" if is_not_found(exc) else ""
        print(f"export_sample: database error: {exc.orig}{hint}", file=sys.stderr)
        return 2
    args.output.write_text(
        json.dumps(sample, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    counts = {name: len(table["rows"]) for name, table in sample["tables"].items()}
    print(f"Wrote {args.output.name}: {sample['dataset']}")
    print(", ".join(f"{name} {count}" for name, count in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
