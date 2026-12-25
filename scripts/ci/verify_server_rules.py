"""Verify that a server keeps the rules the project relies on, without changing it.

    python scripts/ci/verify_server_rules.py [--label "TiDB Cloud"]

* It refuses values that break a CHECK rule of the staging tables. TiDB ignores these
  rules until an administrator switches them on.
* It gives the newest load and the newest run the highest number. Several TiDB servers
  that share the work do so only for tables with ``AUTO_ID_CACHE = 1``.
* It lets the read-only account read the warehouse and refuses everything else.

This is for the cloud copy, which has to stay. The integration tests check more, but
they empty the schemas. Here every change is refused or rolled back.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path

from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from olist_analytics.admin import TEST_PREFIX
from olist_analytics.config import ConfigError, DatabaseSettings, load_settings
from olist_analytics.db import (
    error_code,
    is_access_denied,
    make_engine,
    quote_identifier,
    render_sql,
)
from olist_analytics.grants import GrantError, rights_on_schema
from olist_analytics.kpi_export import ExportError, bi_settings

CHECK_VIOLATED = 3819
# One change per CHECK rule in sql/staging/01_staging_tables.sql that breaks it.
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
RUN_LOGS = ("{{raw}}.etl_load_log", "{{staging}}.staging_run_log", "{{staging}}.dq_run_log")
READ_ONLY_REFUSED = (
    "SELECT * FROM {{raw}}.orders LIMIT 1",
    "SELECT * FROM {{staging}}.orders LIMIT 1",
    "UPDATE {{warehouse}}.fact_orders SET item_count = item_count WHERE 1 = 0",
    "DELETE FROM {{warehouse}}.fact_orders WHERE 1 = 0",
)


def check_rule_problems(engine: Engine, db: DatabaseSettings) -> list[str]:
    """CHECK rules that let a wrong value pass."""
    staging = quote_identifier(db.staging_schema)
    found: list[str] = []
    with engine.connect() as conn:
        for name, change in CHECK_VIOLATIONS.items():
            try:
                conn.execute(text(f"UPDATE {staging}.{change}"))
                found.append(f"the CHECK rule {name} lets a wrong value pass")
            except DBAPIError as exc:
                if error_code(exc) != CHECK_VIOLATED or name not in str(exc.orig):
                    raise
            finally:
                conn.rollback()
    return found


def numbering_problems(engine: Engine, db: DatabaseSettings) -> list[str]:
    """Logs in which the newest row may not get the highest number."""
    found: list[str] = []
    with engine.connect() as conn:
        if "TiDB" not in str(conn.execute(text("SELECT VERSION()")).scalar_one()):
            return found  # always one server
        for log in RUN_LOGS:
            table = render_sql(log, db)
            definition = str(conn.execute(text(f"SHOW CREATE TABLE {table}")).one()[1])
            if "AUTO_ID_CACHE=1 " not in definition:
                found.append(f"{table} lacks AUTO_ID_CACHE = 1, so its numbers may go back")
    return found


def read_only_problems(engine: Engine, db: DatabaseSettings) -> list[str]:
    """What the account behind ``engine`` may do besides reading the warehouse."""
    expected: dict[str, set[str]] = {
        db.raw_schema: set(),
        db.staging_schema: set(),
        db.warehouse_schema: {"SELECT", "SHOW VIEW"},
    }
    found: list[str] = []
    with engine.connect() as conn:
        grants = [str(line) for line in conn.execute(text("SHOW GRANTS")).scalars()]
        for schema, rights in expected.items():
            granted = rights_on_schema(grants, schema).granted
            if granted != rights:
                names = ", ".join(sorted(granted)) or "none"
                found.append(f"rights of the read-only account on {schema}: {names}")
        for statement in READ_ONLY_REFUSED:
            try:
                conn.execute(text(render_sql(statement, db)))
                found.append(f"the read-only account may run {render_sql(statement, db)}")
            except DBAPIError as exc:
                if not is_access_denied(exc):
                    raise
            finally:
                conn.rollback()
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the rules that the server must keep.")
    parser.add_argument("--label", default="database", help="Server name for the summary")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        settings = replace(settings, db=settings.db.with_schema_prefix(TEST_PREFIX))
        engine, read_only = make_engine(settings), make_engine(bi_settings(settings))
        try:
            found = [
                *check_rule_problems(engine, settings.db),
                *numbering_problems(engine, settings.db),
                *read_only_problems(read_only, settings.db),
            ]
        finally:
            engine.dispose()
            read_only.dispose()
    except (ConfigError, ExportError, GrantError) as exc:
        print(f"verify_server_rules: {exc}", file=sys.stderr)
        return 2
    except DBAPIError as exc:
        print(f"verify_server_rules: database error: {exc.orig}", file=sys.stderr)
        return 2
    if found:
        print(f"{args.label}: the server breaks a rule", file=sys.stderr)
        for problem in found:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    line = (
        f"{args.label}: {len(CHECK_VIOLATIONS)} CHECK rules enforced, runs numbered in order; "
        "raw data, staging and changes refused to the read-only account"
    )
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
