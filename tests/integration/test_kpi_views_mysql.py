"""KPI views and the read-only account, on SYNTHETIC data in the ``olist_test_*`` schemas.

``_expected`` recalculates every view in plain Python, with exact fractions, from
the timestamps, items, payments and reviews in the star schema. It shares no SQL
and no rounding with the views.
"""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from dotenv import dotenv_values
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import OperationalError

from helpers import TEST_PREFIX, assert_denied, load_ci_script, reset_test_schemas
from olist_analytics.config import DatabaseSettings, Settings, load_settings
from olist_analytics.db import make_engine, quote_identifier, run_sql_file
from olist_analytics.grants import rights_on_schema
from olist_analytics.ingestion import ingest_directory, init_raw_layer
from olist_analytics.staging import init_staging_audit, run_staging
from olist_analytics.warehouse import KPI_VIEWS, WarehouseError, run_warehouse

pytestmark = pytest.mark.integration

Row = dict[str, Any]
verify_kpis = load_ci_script("verify_kpis")
verify_server_rules = load_ci_script("verify_server_rules")

# The columns that identify a row. A new view must be added here and to _expected.
KEYS = {
    "kpi_overview": (),
    "kpi_by_month": ("calendar_month",),
    "kpi_by_customer_state": ("customer_state",),
    "kpi_delivery_stages_by_month": ("calendar_month",),
    "kpi_by_route": ("seller_state", "customer_state"),
    "kpi_by_seller": ("seller_id",),
    "kpi_by_category": ("category",),
    "kpi_by_delivery_result": ("sort_order",),
    "kpi_by_payment_type": ("payment_type",),
    "kpi_by_order_status": ("order_status",),
}


@pytest.fixture(scope="module")
def settings() -> Settings:
    loaded = load_settings()
    if not loaded.db.has_usable_password:
        pytest.skip("OLIST_DB_PASSWORD not configured; MySQL integration tests skipped.")
    return replace(loaded, db=loaded.db.with_schema_prefix(TEST_PREFIX))


@pytest.fixture(scope="module")
def engine(settings: Settings, sample_dir: Path) -> Iterator[Engine]:
    """The warehouse, freshly built from the synthetic sample."""
    eng = make_engine(settings)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"MySQL not reachable: {exc.orig}")
    _load_sample(eng, settings, sample_dir)
    yield eng
    eng.dispose()


@pytest.fixture
def restore(engine: Engine, settings: Settings) -> Iterator[None]:
    """For tests that change staging or the warehouse."""
    yield
    _rebuild(engine, settings)


def _load_sample(engine: Engine, settings: Settings, sample_dir: Path) -> None:
    reset_test_schemas(engine, settings)
    init_raw_layer(engine, settings.db, settings.project_root)
    init_staging_audit(engine, settings.db, settings.project_root)
    ingest_directory(engine, settings.db, sample_dir, allow_synthetic=True)
    _rebuild(engine, settings)


def _rebuild(engine: Engine, settings: Settings) -> None:
    run_staging(engine, settings.db, settings.project_root)
    run_warehouse(engine, settings.db, settings.project_root)


# ---------------------------------------------------------------- reading
def _rows(conn: Connection, db: DatabaseSettings, name: str) -> list[Row]:
    """All rows of a warehouse table or view, which must not raise a warning."""
    target = f"{quote_identifier(db.warehouse_schema)}.{quote_identifier(name)}"
    rows = [dict(row) for row in conn.execute(text(f"SELECT * FROM {target}")).mappings()]
    assert conn.execute(text("SHOW WARNINGS")).all() == [], name  # e.g. division by zero
    return rows


def _kpis(engine: Engine, db: DatabaseSettings) -> dict[str, dict[tuple[str, ...], Row]]:
    with engine.connect() as conn:
        return {view: _keyed(view, _rows(conn, db, view)) for view in KPI_VIEWS}


def _keyed(view: str, rows: list[Row]) -> dict[tuple[str, ...], Row]:
    keyed = {tuple(str(row[column]) for column in KEYS[view]): row for row in rows}
    assert len(keyed) == len(rows), f"{view} has two rows for the same key"
    return keyed


# ---------------------------------------------------------------- recalculation
def _divide(total: Any, count: Any, places: int) -> Decimal | None:
    """``total / count`` rounded half up, or None if there is nothing to divide by."""
    if not count:
        return None
    exact = Fraction(total) / Fraction(count) * 10**places
    nearest = int(abs(exact) + Fraction(1, 2))
    return Decimal(nearest if exact >= 0 else -nearest).scaleb(-places)


def _mean(values: Iterable[Any], places: int = 2) -> Decimal | None:
    known = [value for value in values if value is not None]
    return _divide(sum(known), len(known), places)


def _groups(records: Iterable[Row], key: Callable[[Row], Any]) -> list[tuple[Any, list[Row]]]:
    groups: dict[Any, list[Row]] = defaultdict(list)
    for record in records:
        groups[key(record)].append(record)
    return list(groups.items())


def _money(items: list[Row]) -> Row:
    value = sum((i["price"] for i in items), Decimal(0))
    freight = sum((i["freight_value"] for i in items), Decimal(0))
    return {
        "item_value": value,
        "freight_value": freight,
        "freight_pct": _divide(100 * freight, value, 1),
    }


def _punctuality(orders: list[Row]) -> Row:
    late_by = [o["late_by"] for o in orders if o["late_by"] is not None]
    on_time = sum(days <= 0 for days in late_by)
    return {
        "orders": len(orders),
        "delivered_orders": len(late_by),
        "late_orders": len(late_by) - on_time,
        "on_time_pct": _divide(100 * on_time, len(late_by), 1),
    }


def _reviews(orders: list[Row]) -> Row:
    scores = [score for o in orders for score in o["scores"]]
    return {"reviews": len(scores), "avg_review_score": _mean(scores)}


def _stage(orders: list[Row], number: int) -> Decimal | None:
    seconds = [o["stages"][number] for o in orders if o["stages"]]
    return _divide(sum(seconds), 86400 * len(seconds), 2)


def _order_kpis(orders: list[Row]) -> Row:
    return {
        **_punctuality(orders),
        "avg_delivery_days": _mean(o["delivery_days"] for o in orders),
        "avg_days_late": _mean(o["late_by"] for o in orders if (o["late_by"] or 0) > 0),
        **_money([item for o in orders for item in o["items"]]),
        **_reviews(orders),
    }


def _delivery_result(order: Row) -> tuple[int, str]:
    if order["late_by"] is None:
        return 5, "not delivered"
    for highest, result in ((-8, (1, "8+ days early")), (0, (2, "0-7 days early"))):
        if order["late_by"] <= highest:
            return result
    return (3, "1-7 days late") if order["late_by"] <= 7 else (4, "8+ days late")


def _expected(conn: Connection, db: DatabaseSettings) -> dict[str, list[Row]]:
    customers = {c["customer_key"]: c for c in _rows(conn, db, "dim_customer")}
    sellers = {s["seller_key"]: s for s in _rows(conn, db, "dim_seller")}
    products = {p["product_key"]: p for p in _rows(conn, db, "dim_product")}
    payments = _rows(conn, db, "fact_payments")
    orders: dict[int, Row] = {}
    for o in _rows(conn, db, "fact_orders"):
        delivered = o["delivered_customer_ts"] if o["order_status"] == "delivered" else None
        times: list[Any] = [
            o["purchase_ts"],
            o["approved_ts"],
            o["delivered_carrier_ts"],
            delivered,
        ]
        orders[o["order_key"]] = {
            "date": o["purchase_ts"].date(),
            "month": o["purchase_ts"].strftime("%Y-%m"),
            "status": o["order_status"],
            "state": customers[o["customer_key"]]["state"] or "unknown",
            "delivery_days": delivered
            and _divide((delivered - o["purchase_ts"]).total_seconds(), 86400, 2),
            "late_by": delivered and (delivered.date() - o["estimated_delivery_date"]).days,
            "stages": all(times) and [(b - a).total_seconds() for a, b in pairwise(times)],
            "items": [],
            "scores": [],
        }
    items = _rows(conn, db, "fact_order_items")
    for item in items:
        orders[item["order_key"]]["items"].append(item)
        item["seller"] = sellers[item["seller_key"]]
        item["product"] = products[item["product_key"]]
        item["route"] = (
            item["seller"]["state"] or "unknown",
            orders[item["order_key"]]["state"],
        )
    for review in _rows(conn, db, "fact_reviews"):
        orders[review["order_key"]]["scores"].append(review["review_score"])

    def orders_of(lines: list[Row]) -> list[Row]:
        return [orders[key] for key in {line["order_key"] for line in lines}]

    every = list(orders.values())
    paid = sum(p["payment_value"] for p in payments)
    return {
        "kpi_overview": [
            {
                "first_order_date": min(o["date"] for o in every),
                "last_order_date": max(o["date"] for o in every),
                **_order_kpis(every),
                "avg_approval_days": _stage(every, 0),
                "avg_handling_days": _stage(every, 1),
                "avg_transit_days": _stage(every, 2),
            }
        ],
        "kpi_by_month": [
            {"calendar_month": month, **_order_kpis(group)}
            for month, group in _groups(every, lambda o: o["month"])
        ],
        "kpi_by_customer_state": [
            {"customer_state": state, **_order_kpis(group)}
            for state, group in _groups(every, lambda o: o["state"])
        ],
        "kpi_delivery_stages_by_month": [
            {
                "calendar_month": month,
                "measured_orders": sum(1 for o in group if o["stages"]),
                "avg_approval_days": _stage(group, 0),
                "avg_handling_days": _stage(group, 1),
                "avg_transit_days": _stage(group, 2),
            }
            for month, group in _groups(every, lambda o: o["month"])
        ],
        "kpi_by_route": [
            {
                "seller_state": route[0],
                "customer_state": route[1],
                **_punctuality(orders_of(lines)),
                "avg_delivery_days": _mean(o["delivery_days"] for o in orders_of(lines)),
                "avg_transit_days": _stage(orders_of(lines), 2),
                "items": len(lines),
                **_money(lines),
            }
            for route, lines in _groups(items, lambda i: i["route"])
        ],
        "kpi_by_seller": [
            {
                "seller_id": seller_id,
                "seller_state": lines[0]["seller"]["state"] or "unknown",
                **_punctuality(orders_of(lines)),
                "avg_handling_days": _stage(orders_of(lines), 1),
                "items": len(lines),
                **_money(lines),
            }
            for seller_id, lines in _groups(items, lambda i: i["seller"]["seller_id"])
        ],
        "kpi_by_category": [
            {
                "category": category,
                "orders": len(orders_of(lines)),
                "items": len(lines),
                **_money(lines),
                "avg_item_weight_g": _mean((i["product"]["weight_g"] for i in lines), 0),
            }
            for category, lines in _groups(items, lambda i: i["product"]["category_name_english"])
        ],
        "kpi_by_delivery_result": [
            {
                "sort_order": result[0],
                "delivery_result": result[1],
                "orders": len(group),
                **_reviews(group),
            }
            for result, group in _groups(every, _delivery_result)
        ],
        "kpi_by_payment_type": [
            {
                "payment_type": payment_type,
                "orders": len(orders_of(group)),
                "payments": len(group),
                "payment_value": sum(p["payment_value"] for p in group),
                "payment_value_pct": _divide(100 * sum(p["payment_value"] for p in group), paid, 1),
                "avg_installments": _mean(p["payment_installments"] for p in group),
            }
            for payment_type, group in _groups(payments, lambda p: p["payment_type"])
        ],
        "kpi_by_order_status": [
            {
                "order_status": status,
                "orders": len(group),
                "orders_pct": _divide(100 * len(group), len(every), 1),
                "item_value": _money([i for o in group for i in o["items"]])["item_value"],
                "freight_value": _money([i for o in group for i in o["items"]])["freight_value"],
            }
            for status, group in _groups(every, lambda o: o["status"])
        ],
    }


# ---------------------------------------------------------------- KPI values
def test_kpis_are_identical_to_the_committed_report(engine: Engine, settings: Settings) -> None:
    """CI runs this on MySQL 8.0, MySQL 8.4, TiDB 7.5 and TiDB 8.5: all must agree."""
    with engine.connect() as conn:
        report = verify_kpis.render(conn, settings.db)
    assert report == verify_kpis.REPORT.read_text(encoding="utf-8")


def test_the_report_refuses_data_that_is_not_synthetic(engine: Engine, settings: Settings) -> None:
    """A report on original data must never end up in this public repository."""
    log = f"{quote_identifier(settings.db.staging_schema)}.staging_run_log"
    with engine.connect() as conn:
        for change in ("is_synthetic = 0", "status = 'failed'"):
            conn.execute(text(f"UPDATE {log} SET {change}"))
            with pytest.raises(verify_kpis.KpiError, match="synthetic sample"):
                verify_kpis.render(conn, settings.db)
            conn.rollback()


def test_the_comparison_fails_if_a_single_kpi_differs(
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert verify_kpis.main(["--label", "engine"]) == 0
    assert "10 KPI views, identical" in capsys.readouterr().out
    committed = verify_kpis.REPORT.read_text(encoding="utf-8")
    changed = tmp_path / "report.md"
    changed.write_text(
        committed.replace("| on_time_pct | 69.1 |", "| on_time_pct | 69.2 |"), "utf-8"
    )
    monkeypatch.setattr(verify_kpis, "REPORT", changed)
    assert verify_kpis.main(["--label", "engine"]) == 1
    differences = capsys.readouterr().err
    assert "-| on_time_pct | 69.2 |" in differences
    assert "+| on_time_pct | 69.1 |" in differences


def test_the_comparison_says_how_to_load_a_missing_sample(
    engine: Engine, settings: Settings, sample_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reset_test_schemas(engine, settings)
    try:
        assert verify_kpis.main([]) == 2
    finally:
        _load_sample(engine, settings, sample_dir)
    assert "olist-pipeline run --sample --schema-prefix olist_test" in capsys.readouterr().err


def _assert_correct(engine: Engine, db: DatabaseSettings) -> dict[str, dict[tuple[str, ...], Row]]:
    actual = _kpis(engine, db)
    with engine.connect() as conn:
        expected = {view: _keyed(view, rows) for view, rows in _expected(conn, db).items()}
    assert actual.keys() == expected.keys() == KEYS.keys()
    for view in KEYS:
        assert actual[view] == expected[view], view
    return actual


def test_kpis_equal_an_independent_calculation(engine: Engine, settings: Settings) -> None:
    _assert_correct(engine, settings.db)


def test_kpis_are_correct_for_cases_the_sample_lacks(
    engine: Engine, settings: Settings, restore: None
) -> None:
    """Missing states, missing approval, handover before approval, free items, an empty month."""
    stg = quote_identifier(settings.db.staging_schema)

    def insert(table: str, columns: str, *rows: str) -> str:
        return f"INSERT INTO {stg}.{table} ({columns}, _record_number) VALUES {', '.join(rows)}"

    order_columns = (
        "order_id, customer_id, order_status, order_purchase_timestamp, order_approved_at, "
        "order_delivered_carrier_date, order_delivered_customer_date, "
        "order_estimated_delivery_date"
    )
    with engine.begin() as conn:
        for statement in (
            insert(
                "customers",
                "customer_id, customer_unique_id, customer_state",
                "('edge_c1', 'edge_p1', NULL, 9001)",
                "('edge_c2', 'edge_p1', NULL, 9002)",
                "('edge_c3', 'edge_p2', 'SP', 9003)",
            ),
            insert("sellers", "seller_id", "('edge_s1', 9001)", "('edge_s2', 9002)"),
            insert(
                "products",
                "product_id, product_category_name, product_category_name_english",
                "('edge_p1', 'gratis', 'free_items', 9001)",
            ),
            insert(
                "orders",
                order_columns,
                # Handed over a day before the approval.
                "('edge_o1', 'edge_c1', 'delivered', '2018-01-10 00:00:00', '2018-01-13 00:00:00', "
                "'2018-01-12 00:00:00', '2018-01-20 00:00:00', '2018-01-20', 9001)",
                # Never approved, as far as the data says.
                "('edge_o2', 'edge_c2', 'delivered', '2018-01-10 00:00:00', NULL, "
                "'2018-01-12 00:00:00', '2018-01-21 12:00:00', '2018-01-20', 9002)",
                # The only order of its month: not delivered, no items, no reviews.
                "('edge_o3', 'edge_c3', 'created', '2016-09-04 21:15:19', NULL, NULL, NULL, "
                "'2016-10-20', 9003)",
            ),
            # Two sellers from the same (unknown) state, and nothing to pay.
            insert(
                "order_items",
                "order_id, order_item_id, product_id, seller_id, shipping_limit_date, price, "
                "freight_value",
                "('edge_o1', 1, 'edge_p1', 'edge_s1', '2018-01-15 00:00:00', 0, 5.00, 9001)",
                "('edge_o1', 2, 'edge_p1', 'edge_s1', '2018-01-15 00:00:00', 0, 5.00, 9002)",
                "('edge_o1', 3, 'edge_p1', 'edge_s2', '2018-01-15 00:00:00', 0, 2.50, 9003)",
            ),
        ):
            conn.execute(text(statement.replace(":", r"\:")))
    run_warehouse(engine, settings.db, settings.project_root)

    kpis = _assert_correct(engine, settings.db)
    empty_month = kpis["kpi_by_month"][("2016-09",)]
    assert (empty_month["orders"], empty_month["delivered_orders"], empty_month["reviews"]) == (
        1,
        0,
        0,
    )
    assert empty_month["item_value"] == 0
    for ratio in ("on_time_pct", "avg_delivery_days", "avg_days_late", "freight_pct"):
        assert empty_month[ratio] is None, ratio
    route = kpis["kpi_by_route"][("unknown", "unknown")]
    assert (route["orders"], route["items"], route["freight_value"]) == (1, 3, Decimal("12.50"))
    assert route["avg_transit_days"] == 8
    assert kpis["kpi_by_seller"][("edge_s1",)]["avg_handling_days"] == -1
    free = kpis["kpi_by_category"][("free_items",)]
    assert (free["item_value"], free["freight_pct"], free["avg_item_weight_g"]) == (0, None, None)
    unknown = kpis["kpi_by_customer_state"][("unknown",)]
    assert (unknown["delivered_orders"], unknown["late_orders"]) == (2, 1)


# ---------------------------------------------------------------- build
def test_an_empty_warehouse_gives_zero_orders_and_no_ratios(
    engine: Engine, settings: Settings, restore: None
) -> None:
    folder = settings.project_root / "sql" / "warehouse"
    with engine.begin() as conn:
        run_sql_file(conn, folder / "01_warehouse_tables.sql", settings.db)
        run_sql_file(conn, folder / "04_kpi_views.sql", settings.db)
    kpis = _kpis(engine, settings.db)
    overview = kpis.pop("kpi_overview")[()]
    counts = {"orders", "delivered_orders", "late_orders"}
    assert {column for column, value in overview.items() if value is not None} == counts
    assert {overview[column] for column in counts} == {0}
    assert not any(kpis.values())


def test_a_failed_build_leaves_no_kpi_views(
    engine: Engine, settings: Settings, restore: None
) -> None:
    """Partly loaded facts would otherwise look like real, much lower KPIs."""

    def views() -> int:
        with engine.connect() as conn:
            count = conn.execute(
                text("SELECT COUNT(*) FROM information_schema.views WHERE table_schema = :s"),
                {"s": settings.db.warehouse_schema},
            ).scalar_one()
        return int(count)

    assert views() == len(KEYS) + 1  # and order_measures
    with engine.begin() as conn:
        conn.execute(
            text(f"DROP TABLE {quote_identifier(settings.db.staging_schema)}.order_payments")
        )
    with pytest.raises(WarehouseError, match=r"03_load_facts\.sql"):
        run_warehouse(engine, settings.db, settings.project_root)
    assert views() == 0


# ---------------------------------------------------------------- read-only account
@pytest.fixture(scope="module")
def bi_engine(engine: Engine, settings: Settings) -> Iterator[Engine]:
    """Connects as the account of ``create_bi_user.example.sql``."""
    values = {**dotenv_values(settings.project_root / ".env"), **os.environ}
    password = values.get("OLIST_DB_BI_PASSWORD")
    if not password:
        pytest.skip("OLIST_DB_BI_PASSWORD not configured; the read-only account is not tested.")
    user = values.get("OLIST_DB_BI_USER") or "olist_bi"
    eng = make_engine(replace(settings, db=replace(settings.db, user=user, password=password)))
    yield eng
    eng.dispose()


def test_bi_account_reads_the_same_kpis(
    engine: Engine, bi_engine: Engine, settings: Settings
) -> None:
    assert _kpis(bi_engine, settings.db) == _kpis(engine, settings.db)


def test_bi_account_may_only_read_the_warehouse(bi_engine: Engine, settings: Settings) -> None:
    with bi_engine.connect() as conn:
        grants = [str(grant) for grant in conn.execute(text("SHOW GRANTS")).scalars()]
    for db in (settings.db, load_settings().db):
        assert rights_on_schema(grants, db.warehouse_schema).granted == {"SELECT", "SHOW VIEW"}
        assert not rights_on_schema(grants, db.staging_schema).granted
        assert not rights_on_schema(grants, db.raw_schema).granted
    assert len(grants) == 3, grants  # "no global rights" and one line per warehouse


def test_bi_account_cannot_count_rows_it_may_not_read(
    bi_engine: Engine, settings: Settings, request: pytest.FixtureRequest
) -> None:
    with bi_engine.connect() as conn:
        version = str(conn.execute(text("SELECT VERSION()")).scalar_one())
    if "TiDB-v8.5" in version:
        reason = "Known gap in TiDB 8.5: see 'Account rights' in docs/DATA_ENGINEERING.md"
        request.node.add_marker(pytest.mark.xfail(strict=True, reason=reason))
    schema = quote_identifier(settings.db.raw_schema)
    assert_denied(bi_engine, f"SELECT COUNT(*) FROM {schema}.orders")


def test_bi_account_is_refused_everything_else(
    engine: Engine, bi_engine: Engine, settings: Settings
) -> None:
    raw, stg, dw = (
        quote_identifier(schema)
        for schema in (
            settings.db.raw_schema,
            settings.db.staging_schema,
            settings.db.warehouse_schema,
        )
    )
    before = _kpis(engine, settings.db)
    for statement in (
        f"SELECT * FROM {raw}.orders LIMIT 1",
        f"SELECT * FROM {raw}.etl_load_log LIMIT 1",
        f"SELECT * FROM {stg}.orders LIMIT 1",
        "SELECT user FROM mysql.user",
        f"INSERT INTO {dw}.fact_reviews SELECT * FROM {dw}.fact_reviews",
        f"UPDATE {dw}.fact_orders SET item_count = 0",
        f"DELETE FROM {dw}.fact_reviews",
        f"TRUNCATE TABLE {dw}.fact_reviews",
        f"DROP TABLE {dw}.fact_reviews",
        f"DROP VIEW {dw}.kpi_overview",
        f"ALTER TABLE {dw}.fact_reviews ADD COLUMN extra INT",
        f"CREATE INDEX ix_extra ON {dw}.fact_reviews (review_score)",
        f"CREATE TABLE {dw}.extra (id INT)",
        f"CREATE VIEW {dw}.extra AS SELECT 1 AS one",
        f"CREATE OR REPLACE VIEW {dw}.kpi_overview AS SELECT 1 AS one",
        f"GRANT SELECT ON {raw}.* TO CURRENT_USER()",
    ):
        assert_denied(bi_engine, statement)
    assert _kpis(engine, settings.db) == before


# ---------------------------------------------------------------- the check for the cloud copy
def test_the_rules_of_a_server_are_verified_without_changing_it(
    engine: Engine, bi_engine: Engine, settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _kpis(engine, settings.db)
    assert verify_server_rules.main(["--label", "This server"]) == 0
    assert "This server: 11 CHECK rules enforced, runs numbered" in capsys.readouterr().out
    assert _kpis(engine, settings.db) == before


def test_a_check_rule_that_is_not_enforced_is_found(
    engine: Engine,
    bi_engine: Engine,
    settings: Settings,
    restore: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sellers = f"{quote_identifier(settings.db.staging_schema)}.sellers"
    zip_codes = f"SELECT seller_zip_code_prefix FROM {sellers} ORDER BY seller_id"
    with engine.connect() as conn:
        conn.execute(text(f"ALTER TABLE {sellers} ALTER CONSTRAINT ck_sellers_zip NOT ENFORCED"))
        before = conn.execute(text(zip_codes)).all()
        conn.rollback()
        assert verify_server_rules.main(["--label", "This server"]) == 1
        assert conn.execute(text(zip_codes)).all() == before
    problems = capsys.readouterr().err.splitlines()[1:]
    assert problems == ["  - the CHECK rule ck_sellers_zip lets a wrong value pass"]


def test_an_account_that_may_do_more_than_read_the_warehouse_is_found(
    engine: Engine, settings: Settings
) -> None:
    """The pipeline account stands in for a read-only account with too many rights."""
    found = verify_server_rules.read_only_problems(engine, settings.db)
    assert [problem.split(" on ")[0] for problem in found[:3]] == [
        "rights of the read-only account"
    ] * 3
    assert len(found) == 3 + len(verify_server_rules.READ_ONLY_REFUSED)
