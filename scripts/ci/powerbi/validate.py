"""Compare Power BI with SQL and with an independent calculation, on SYNTHETIC data.

    python scripts/ci/powerbi/validate.py queries sample.json queries.json
    python scripts/ci/powerbi/validate.py compare sample.json results.json

``queries`` writes the DAX queries that desktop.ps1 runs in Power BI Desktop, and
``compare`` checks the answers:

* views: each of the ten KPI views, every row and every column;
* filters: every measure for many combinations of filters that the views do not have,
  against recalculate.py;
* groups: the same, by the columns that visuals put on an axis or in rows;
* tables: every row of every imported table, so the M code is right as well;
* model: tables, columns, relationships, the marked date table, errors.

How values are compared. BLANK is NULL. For counts and sums, BLANK and 0 both mean "no
rows"; for a ratio, 0 and BLANK are different. SQL rounds its ratios half up, so the
answer of Power BI is rounded in the same way first. Power BI calculates ratios in binary
numbers, so they are cut to 12 digits before that: 0.12249999999999999 is 0.1225. Ratios
that SQL has not rounded must agree in 12 digits. Counts, sums, dates and texts must be
equal. Every difference is an error.

``queries`` also makes sure that recalculate.py gives the numbers of every KPI view, so
the two references agree with each other before Power BI is asked.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Context, Decimal
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path
from typing import Any

from recalculate import (
    MEASURES,
    Filter,
    Model,
    Row,
    Value,
    build_model,
    group_values,
    is_empty,
    recalculate,
    source_rows,
)

SYNTHETIC = "SYNTHETIC sample data"
DIGITS = Context(prec=12, rounding=ROUND_HALF_EVEN)
SHOWN = 12  # differences printed for each check


class ValidationError(RuntimeError):
    """The input files cannot be used."""


# ------------------------------------------------------------------ what to compare
@dataclass(frozen=True)
class View:
    """A KPI view: its key columns, and the measure for each other column."""

    keys: dict[str, str]
    measures: dict[str, str]


_DELIVERY = {
    "orders": "Orders",
    "delivered_orders": "Delivered orders",
    "late_orders": "Late orders",
    "on_time_pct": "On-time %",
}
_SALES = {"item_value": "Item value", "freight_value": "Freight", "freight_pct": "Freight %"}
_TIMES = {
    "avg_delivery_days": "Average delivery days",
    "avg_days_late": "Average days late",
}
_STAGES = {
    "avg_approval_days": "Average approval days",
    "avg_handling_days": "Average handling days",
    "avg_transit_days": "Average transit days",
}
_REVIEWS = {"reviews": "Reviews", "avg_review_score": "Average review score"}

VIEWS: dict[str, View] = {
    "kpi_overview": View(
        {},
        {"first_order_date": "First order date", "last_order_date": "Last order date"}
        | _DELIVERY
        | _TIMES
        | _STAGES
        | _SALES
        | _REVIEWS,
    ),
    "kpi_by_month": View({"calendar_month": "Date[Month]"}, _DELIVERY | _TIMES | _SALES | _REVIEWS),
    "kpi_by_customer_state": View(
        {"customer_state": "Customer[Customer state]"}, _DELIVERY | _TIMES | _SALES | _REVIEWS
    ),
    "kpi_delivery_stages_by_month": View(
        {"calendar_month": "Date[Month]"}, {"measured_orders": "Measured orders"} | _STAGES
    ),
    "kpi_by_route": View(
        {"seller_state": "Seller[Seller state]", "customer_state": "Customer[Customer state]"},
        _DELIVERY
        | {
            "avg_delivery_days": "Average delivery days",
            "avg_transit_days": "Average transit days",
            "items": "Items",
        }
        | _SALES,
    ),
    "kpi_by_seller": View(
        {"seller_id": "Seller[Seller ID]", "seller_state": "Seller[Seller state]"},
        _DELIVERY | {"avg_handling_days": "Average handling days", "items": "Items"} | _SALES,
    ),
    "kpi_by_category": View(
        {"category": "Product[Category]"},
        {"orders": "Orders", "items": "Items"}
        | _SALES
        | {"avg_item_weight_g": "Average item weight"},
    ),
    "kpi_by_delivery_result": View(
        {
            "sort_order": "Orders[Delivery result order]",
            "delivery_result": "Orders[Delivery result]",
        },
        {"orders": "Orders"} | _REVIEWS,
    ),
    "kpi_by_payment_type": View(
        {"payment_type": "Payments[Payment type]"},
        {
            "orders": "Orders",
            "payments": "Payments",
            "payment_value": "Payment value",
            "payment_value_pct": "Payment value %",
            "avg_installments": "Average installments",
        },
    ),
    "kpi_by_order_status": View(
        {"order_status": "Orders[Order status]"},
        {
            "orders": "Orders",
            "orders_pct": "Orders %",
            "item_value": "Item value",
            "freight_value": "Freight",
        },
    ),
}

# Columns that the visuals use as an axis or as rows, alone and together.
GROUPS: tuple[tuple[str, ...], ...] = (
    ("Date[Year]",),
    ("Date[Quarter]",),
    ("Date[Month]",),
    ("Date[Month name]",),
    ("Date[Weekday]",),
    ("Date[Date]",),
    ("Customer[Customer state]",),
    ("Customer[Customer city]",),
    ("Seller[Seller state]",),
    ("Seller[Seller ID]",),
    ("Seller[Seller city]",),
    ("Product[Category]",),
    ("Orders[Order status]",),
    ("Orders[Delivery result]",),
    ("Orders[Order type]",),
    ("Orders[Order number of customer]",),
    ("Payments[Payment type]",),
    ("Payments[Installments]",),
    ("Reviews[Score]",),
    ("Date[Month]", "Orders[Order type]"),
    ("Date[Year]", "Customer[Customer state]"),
    ("Customer[Customer state]", "Seller[Seller state]"),
    ("Orders[Order status]", "Payments[Payment type]"),
    ("Product[Category]", "Reviews[Score]"),
)
# Groups that are also checked with a filter from a slicer or from another visual.
FILTERED_GROUPS = (
    ("Date[Month]",),
    ("Customer[Customer state]",),
    ("Seller[Seller ID]",),
    ("Product[Category]",),
    ("Orders[Order status]",),
    ("Payments[Payment type]",),
)

# The model of docs/POWERBI_MODEL.md: many side, one side.
RELATIONSHIPS = {
    ("Orders[Purchase date]", "Date[Date]"),
    ("Orders[Customer key]", "Customer[Customer key]"),
    ("Items[Order key]", "Orders[Order key]"),
    ("Payments[Order key]", "Orders[Order key]"),
    ("Reviews[Order key]", "Orders[Order key]"),
    ("Items[Seller key]", "Seller[Seller key]"),
    ("Items[Product key]", "Product[Product key]"),
}
TABLES = (
    "Date",
    "Customer",
    "Seller",
    "Product",
    "Orders",
    "Items",
    "Payments",
    "Reviews",
    "Data source",
)
MEASURE_TABLE = "KPIs"


# ------------------------------------------------------------------ DAX
def dax_column(column: str) -> str:
    """``Date[Month]`` as DAX writes it: ``'Date'[Month]``."""
    table, _, name = column.partition("[")
    return f"'{table}'[{name}"


def dax_value(value: Any) -> str:
    if isinstance(value, date):
        return f"DATE({value.year}, {value.month}, {value.day})"
    if isinstance(value, int):
        return str(value)
    return '"' + str(value).replace('"', '""') + '"'


def dax_filter(item: Filter) -> str:
    column = dax_column(item.column)
    if item.column == "Date[Date]":
        first, last = (dax_value(day) for day in item.values)
        return f"FILTER(ALL({column}), {column} >= {first} && {column} <= {last})"
    return f"TREATAS({{{', '.join(map(dax_value, item.values))}}}, {column})"


def dax_measures(names: Sequence[str]) -> str:
    return ", ".join(f'"{name}", [{name}]' for name in names)


def dax_groups(columns: Sequence[str], filters: Sequence[Filter], names: Sequence[str]) -> str:
    """The query that a visual with these columns and measures sends."""
    parts = [*map(dax_column, columns), *map(dax_filter, filters), dax_measures(names)]
    return f"EVALUATE SUMMARIZECOLUMNS({', '.join(parts)})"


def dax_totals(filters: Sequence[Filter], names: Sequence[str]) -> str:
    row = f"ROW({dax_measures(names)})"
    if not filters:
        return f"EVALUATE {row}"
    return f"EVALUATE CALCULATETABLE({row}, {', '.join(map(dax_filter, filters))})"


# ------------------------------------------------------------------ filters
def choices(model: Model) -> list[tuple[Filter, ...]]:
    """For each column with a filter, the selections to test. The rarer ones matter most."""

    def ranked(rows: list[Row], column: str) -> list[Any]:
        counts = Counter(row[column] for row in rows)
        return [value for value, _ in sorted(counts.items(), key=lambda x: (-x[1], str(x[0])))]

    without_items = [row for row in model.orders if not model.details("Items", row)]
    if not without_items:
        raise ValidationError("The sample has no orders without items, which the tests need")
    status = ranked(without_items, "Orders[Order status]")
    states = ranked(model.orders, "Customer[Customer state]")
    sellers = ranked(model.items, "Seller[Seller ID]")
    seller_states = ranked(model.items, "Seller[Seller state]")
    categories = ranked(model.items, "Product[Category]")
    types = ranked(model.payments, "Payments[Payment type]")
    last = model.last_day
    return [
        (
            Filter("Date[Date]", (date(2018, 1, 1), last)),
            Filter("Date[Date]", (date(2017, 3, 10), date(2017, 9, 20))),
            Filter("Date[Date]", (date(last.year, last.month, 1), max(_days(model)))),
        ),
        (
            Filter("Customer[Customer state]", (states[0],)),
            Filter("Customer[Customer state]", (states[1], states[-1])),
        ),
        (
            Filter("Seller[Seller ID]", (sellers[0],)),
            Filter("Seller[Seller ID]", (sellers[1], sellers[2], sellers[-1])),
        ),
        (Filter("Seller[Seller state]", (seller_states[0],)),),
        (
            Filter("Product[Category]", (categories[0],)),
            Filter("Product[Category]", (categories[1], categories[-1])),
        ),
        (
            Filter("Payments[Payment type]", (types[0],)),
            Filter("Payments[Payment type]", (types[1], types[2])),
        ),
        (
            Filter("Orders[Order status]", (status[0],)),
            Filter("Orders[Order status]", ("delivered",)),
            Filter("Orders[Order status]", ("canceled", "shipped")),
        ),
        (Filter("Orders[Delivery result]", ("1-7 days late", "8+ days late")),),
        (Filter("Orders[Order type]", ("Repeat order",)),),
        (Filter("Reviews[Score]", (1,)),),
    ]


def _days(model: Model) -> list[date]:
    return [row["Date[Date]"] for row in model.dates]


def filter_sets(model: Model) -> list[tuple[Filter, ...]]:
    """No filter, every single one, every pair, and three at once."""
    options = choices(model)
    found: list[tuple[Filter, ...]] = [()]
    found += [(item,) for group in options for item in group]
    for left, right in combinations(options, 2):
        found += product(left, right)
    dates, states, sellers, _, categories, payments = options[:6]
    found += product(dates, states[:1], payments)
    found += product(dates[:1], sellers[1:], categories)
    return found


@dataclass(frozen=True)
class Query:
    """A DAX query with the columns of its answer and the rows it must give."""

    id: str
    dax: str
    keys: tuple[str, ...]
    names: tuple[str, ...]
    kinds: tuple[str, ...]
    rows: dict[tuple[Any, ...], tuple[Value, ...]]
    digits: Mapping[tuple[tuple[Any, ...], str], int] | None = None  # rounded by SQL


def view_queries(sample: Mapping[str, Any]) -> Iterator[Query]:
    for name, view in VIEWS.items():
        table = sample["kpis"][name]
        columns = [column["name"] for column in table["columns"]]
        if set(columns) != {*view.keys, *view.measures}:
            raise ValidationError(f"{name} has other columns than expected: {columns}")
        measures = tuple(view.measures.values())
        rows, digits = {}, {}
        for row in source_rows(table):
            key = tuple(row[column] for column in view.keys)
            if key in rows:
                raise ValidationError(f"{name} has two rows for {key}")
            values: list[Value] = []
            for column, measure in view.measures.items():
                value = row[column]
                if MEASURES[measure] == "ratio" and value is not None:
                    digits[key, measure] = -value.as_tuple().exponent
                    if column.endswith("_pct"):  # 0 to 100 in SQL, 0 to 1 in Power BI
                        digits[key, measure] += 2
                        value = value.scaleb(-2)
                values.append(value)
            rows[key] = tuple(values)
        keys = tuple(view.keys.values())
        dax = dax_groups(keys, (), measures) if keys else dax_totals((), measures)
        kinds = tuple(MEASURES[measure] for measure in measures)
        yield Query(f"view {name}", dax, keys, measures, kinds, rows, digits)


def filter_queries(model: Model) -> Iterator[Query]:
    names, kinds = tuple(MEASURES), tuple(MEASURES.values())
    for filters in filter_sets(model):
        label = " and ".join(f"{f.column} = {'..'.join(map(str, f.values))}" for f in filters)
        rows = {(): tuple(recalculate(model, filters).values())}
        yield Query(f"filter {label or 'none'}", dax_totals(filters, names), (), names, kinds, rows)


def group_queries(model: Model) -> Iterator[Query]:
    # The label is the same everywhere, so a visual with it would show every combination.
    names = tuple(name for name in MEASURES if name != "Dataset label")
    kinds = tuple(MEASURES[name] for name in names)
    options = [group[0] for group in choices(model)]
    tests: list[tuple[tuple[str, ...], tuple[Filter, ...]]] = [(group, ()) for group in GROUPS]
    for group in FILTERED_GROUPS:
        tests += [(group, (item,)) for item in options if item.column not in group]
    for columns, filters in tests:
        rows = {}
        for key in group_values(model, columns):
            chosen = [
                Filter(column, (value, value) if column == "Date[Date]" else (value,))
                for column, value in zip(columns, key, strict=True)
            ]
            values = recalculate(model, [*filters, *chosen])
            if not is_empty(values):
                rows[key] = tuple(values[name] for name in names)
        label = " and ".join(f"{f.column} = {'..'.join(map(str, f.values))}" for f in filters)
        yield Query(
            f"group {', '.join(columns)}" + (f" with {label}" if label else ""),
            dax_groups(columns, filters, names),
            columns,
            names,
            kinds,
            rows,
        )


def table_queries(model: Model) -> Iterator[Query]:
    """Every row of a table, with a running number because rows may be equal."""
    for table in TABLES:
        rows = model.table(table)
        columns = tuple(column for column in rows[0] if column.startswith(f"{table}["))
        parts = ", ".join(f'"c{i}", {dax_column(column)}' for i, column in enumerate(columns))
        kinds = tuple("exact" for _ in columns)
        expected = {(i,): tuple(row[c] for c in columns) for i, row in enumerate(rows)}
        dax = f"EVALUATE SELECTCOLUMNS('{table}', {parts})"
        yield Query(f"table {table}", dax, ("#",), columns, kinds, expected)


def blank_member_query() -> Query:
    """Power BI adds a blank row to a table if a key on the many side has no partner."""
    keys = tuple(sorted({one for _, one in RELATIONSHIPS}))
    parts = ", ".join(
        f'"{key}", COUNTROWS(VALUES({dax_column(key)})) - COUNTROWS(DISTINCT({dax_column(key)}))'
        for key in keys
    )
    zeros: tuple[Value, ...] = tuple(0 for _ in keys)
    names = tuple(f"keys without a row in {key}" for key in keys)
    kinds = tuple("count" for _ in keys)
    return Query("model orphans", f"EVALUATE ROW({parts})", (), names, kinds, {(): zeros})


def all_queries(sample: Mapping[str, Any]) -> list[Query]:
    model = build_model(sample)
    return [
        *view_queries(sample),
        *filter_queries(model),
        *group_queries(model),
        *table_queries(model),
        blank_member_query(),
    ]


# ------------------------------------------------------------------ comparison
def round_half_up(value: Decimal, digits: int) -> Decimal:
    """Rounds like MySQL, after cutting the noise of binary numbers."""
    return DIGITS.create_decimal(value).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)


def equal(expected: Value, actual: Any, kind: str, digits: int | None = None) -> bool:
    """Whether Power BI's answer is right. ``digits`` if SQL has rounded the expected value."""
    if kind in {"count", "amount"}:
        expected, actual = expected or 0, 0 if actual is None else actual
    if expected is None or actual is None:
        return expected is None and actual is None
    if isinstance(expected, date):  # also datetime
        if not isinstance(actual, str):
            return False
        moment = datetime.fromisoformat(actual)
        if not isinstance(expected, datetime):
            expected = datetime(expected.year, expected.month, expected.day)
        return moment == expected
    if isinstance(expected, str):
        return isinstance(actual, str) and actual == expected
    if isinstance(actual, bool) or not isinstance(actual, int | Decimal):
        return False
    number = Decimal(actual)
    if digits is not None:
        return round_half_up(number, digits) == expected
    if kind != "ratio":
        return number == expected
    exact = Fraction(expected)
    wanted = DIGITS.divide(Decimal(exact.numerator), Decimal(exact.denominator))
    # Twice 12 digits can round a last digit differently, so one step of it is allowed.
    step = Decimal(1).scaleb(wanted.adjusted() - 11) if wanted else Decimal("1e-12")
    return abs(DIGITS.create_decimal(number) - wanted) <= step


def show(value: Any) -> str:
    if value is None:
        return "BLANK"
    return str(float(value)) if isinstance(value, Fraction) else str(value)


def _key(value: Any) -> Any:
    """A key from the answer in the type of the expected keys."""
    if isinstance(value, str) and len(value) == 19 and value.endswith("T00:00:00"):
        return date.fromisoformat(value[:10])
    if isinstance(value, Decimal) and value == int(value):
        return int(value)
    return value


def compare_query(query: Query, answer: Mapping[str, Any] | None) -> Iterator[str]:
    """Every difference between the answer and the expected rows."""
    if answer is None:
        yield "no answer"
        return
    if answer.get("error"):
        yield f"error: {answer['error']}"
        return
    if query.keys == ("#",):
        yield from _compare_tables(query, answer["rows"])
        return
    width, found = len(query.keys), set()
    for row in answer["rows"]:
        if len(row) != width + len(query.names):
            yield f"{len(row)} columns instead of {width + len(query.names)}"
            return
        key = tuple(_key(value) for value in row[:width])
        name = ", ".join(map(show, key)) or "total"
        if key in found:
            yield f"{name}: row is there twice"
            continue
        found.add(key)
        if key not in query.rows:
            yield f"{name}: row must not be there"
            continue
        for measure, kind, expected, actual in zip(
            query.names, query.kinds, query.rows[key], row[width:], strict=True
        ):
            digits = (query.digits or {}).get((key, measure))
            if not equal(expected, actual, kind, digits):
                yield f"{name}: {measure} is {show(actual)}, expected {show(expected)}"
    for key in query.rows:
        if key not in found:
            yield f"{', '.join(map(show, key)) or 'total'}: row is missing"


def _compare_tables(query: Query, rows: Sequence[Sequence[Any]]) -> Iterator[str]:
    """Rows without a key, sorted on both sides."""

    def text(value: Any) -> str:
        if isinstance(value, datetime):
            return repr(value.isoformat())
        if isinstance(value, date):
            return repr(f"{value.isoformat()}T00:00:00")
        if isinstance(value, bool):
            return repr(value)
        if isinstance(value, int | Decimal):
            return f"{Decimal(value).normalize():f}"
        return "BLANK" if value is None else repr(value)

    expected = Counter(tuple(map(text, row)) for row in query.rows.values())
    actual = Counter(tuple(map(text, row)) for row in rows)
    if len(rows) != len(query.rows):
        yield f"{len(rows)} rows, expected {len(query.rows)}"
    names = ", ".join(query.names)
    for row, count in (expected - actual).items():
        yield f"row is missing ({count}x): {', '.join(row)} [{names}]"
    for row, count in (actual - expected).items():
        yield f"row must not be there ({count}x): {', '.join(row)} [{names}]"


def check_references(sample: Mapping[str, Any]) -> list[str]:
    """Differences between the SQL views and recalculate.py. Power BI takes no part."""
    model, problems = build_model(sample), []
    for query in view_queries(sample):
        rows = []
        for key in group_values(model, query.keys):
            chosen = [Filter(c, (value,)) for c, value in zip(query.keys, key, strict=True)]
            values = recalculate(model, chosen)
            row = [values[name] for name in query.names]
            if not is_empty(dict(zip(query.names, row, strict=True))):
                rows.append([_as_answer(value) for value in (*key, *row)])
        problems += [f"{query.id}: {text}" for text in compare_query(query, {"rows": rows})]
    return problems


def _as_answer(value: Value) -> Any:
    """A calculated value in the form of an answer of Power BI."""
    if isinstance(value, Fraction):
        return Decimal(value.numerator / value.denominator)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day).isoformat()
    return value


def compare_model(model: Mapping[str, Any], expected: Model) -> Iterator[str]:
    """Checks what Power BI made of the TMDL files. ``model`` is written by desktop.ps1."""
    tables = {table["name"]: table for table in model["tables"]}
    if set(tables) != {*TABLES, MEASURE_TABLE}:
        yield f"tables: {sorted(tables)}, expected {sorted((*TABLES, MEASURE_TABLE))}"
    for name, table in tables.items():
        for part in table["partitions"]:
            if part["mode"] != "Import":
                yield f"{name}: mode {part['mode']}, expected Import"
        for thing in (*table["partitions"], *table["columns"], *table["measures"]):
            if thing["state"] != "Ready" or thing["error"]:
                yield f"{name}: {thing['name']} is {thing['state']}. {thing['error']}"
        for column in table["columns"]:
            if column["summarizeBy"] != "None":
                yield f"{name}[{column['name']}]: summarizeBy {column['summarizeBy']}"
        if name in TABLES:
            wanted = {
                column.split("[")[1][:-1]
                for column in expected.table(name)[0]
                if column.startswith(f"{name}[")
            }
            if missing := wanted - {column["name"] for column in table["columns"]}:
                yield f"{name}: columns are missing: {sorted(missing)}"
    calendar = tables.get("Date", {"dataCategory": "", "columns": []})
    keys = [column["name"] for column in calendar["columns"] if column["isKey"]]
    if calendar["dataCategory"] != "Time" or keys != ["Date"]:
        yield f"Date is not marked as the date table: {calendar['dataCategory']!r}, key {keys}"
    measures = [m["name"] for table in tables.values() for m in table["measures"]]
    if set(measures) != set(MEASURES) or len(measures) != len(MEASURES):
        difference = sorted(set(measures) ^ set(MEASURES))
        yield f"measures differ from the expected ones: {difference}"
    if [name for name, table in tables.items() if table["measures"]] != [MEASURE_TABLE]:
        yield f"measures must be in {MEASURE_TABLE} only"
    found = set()
    for item in model["relationships"]:
        ends = (item["from"], item["to"])
        found.add(ends)
        form = (item["fromCardinality"], item["toCardinality"], item["crossFilter"], item["active"])
        if form != ("Many", "One", "OneDirection", True):
            yield f"relationship {ends[0]} to {ends[1]}: {form}"
        if item["state"] != "Ready":
            yield f"relationship {ends[0]} to {ends[1]}: {item['state']}"
    if found != RELATIONSHIPS or len(model["relationships"]) != len(RELATIONSHIPS):
        yield f"relationships differ: {sorted(found ^ RELATIONSHIPS)}"


@dataclass
class Report:
    lines: list[str]
    failed: int


def compare(sample: Mapping[str, Any], results: Mapping[str, Any]) -> Report:
    """The outcome of every check, with the first differences of each."""
    answers = {item["id"]: item for item in results["queries"]}
    checks: dict[str, tuple[int, int]] = {}
    lines: list[str] = []
    failed = 0

    def record(kind: str, title: str, problems: list[str], values: int) -> None:
        nonlocal failed
        total, wrong = checks.get(kind, (0, 0))
        checks[kind] = (total + 1, wrong + bool(problems))
        counted[kind] = counted.get(kind, 0) + values
        failed += bool(problems)
        if problems:
            lines.append(f"DIFFERENT {title}: {len(problems)}")
            lines.extend(f"    {problem}" for problem in problems[:SHOWN])

    counted: dict[str, int] = {}
    queries = all_queries(sample)
    for query in queries:
        values = len(query.rows) * len(query.names)
        problems = list(compare_query(query, answers.get(query.id)))
        record(query.id.split(" ")[0], query.id, problems, values)
    if unknown := set(answers) - {query.id for query in queries}:
        record("model", "answers to unknown queries", sorted(unknown), len(unknown))
    record("model", "model", list(compare_model(results["model"], build_model(sample))), 1)
    for kind, (total, wrong) in checks.items():
        word = "all equal" if not wrong else f"{wrong} DIFFERENT"
        lines.append(f"{kind}: {total} checks, {counted[kind]} values, {word}")
    return Report(lines, failed)


# ------------------------------------------------------------------ command line
def read_sample(path: Path) -> dict[str, Any]:
    sample: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if not str(sample.get("dataset", "")).startswith(SYNTHETIC):
        raise ValidationError(f"{path.name} does not hold the synthetic sample")
    return sample


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare Power BI with SQL (synthetic data).")
    parser.add_argument("command", choices=["queries", "compare"])
    parser.add_argument("sample", type=Path, help="JSON file of export_sample.py")
    parser.add_argument("file", type=Path, help="Queries to write, or results to read")
    parser.add_argument("--label", default="Power BI", help="Name for the summary")
    args = parser.parse_args(argv)
    try:
        sample = read_sample(args.sample)
        if args.command == "queries":
            if problems := check_references(sample):
                raise ValidationError("recalculate.py differs from SQL: " + "; ".join(problems))
            queries = [{"id": query.id, "dax": query.dax} for query in all_queries(sample)]
            args.file.write_text(
                json.dumps(queries, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            print(f"Wrote {args.file.name}: {len(queries)} queries")
            return 0
        results = json.loads(args.file.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        report = compare(sample, results)
    except (OSError, ValueError, KeyError, ValidationError) as exc:
        print(f"validate: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(f"{args.label}, {sample['dataset']}")
    print("\n".join(report.lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write("\n".join([f"### {args.label}", "", "```", *report.lines, "```", ""]))
    if report.failed:
        print(f"validate: {report.failed} checks found differences", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
