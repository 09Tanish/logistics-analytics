"""Calculate every Power BI measure again, in Python and from the rows of the sample.

The SQL views cover the KPIs without filters. This module says what a measure must
return for any combination of filters. It follows docs/KPIS.md and the definitions in
powerbi/measures.md, never the DAX code, so a mistake in the DAX cannot hide here.

How a filter reaches the rows:

* a filter on dates, customers or orders keeps the orders that match;
* a filter on sellers, products or items keeps the items that match, and the orders with
  at least one of them. Filters on a seller and a category must match the same item;
* filters on payments and reviews work in the same way;
* without a filter on items, orders without items count too.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

Value = int | str | Decimal | Fraction | date | datetime | None
Row = dict[str, Any]

UNKNOWN = "unknown"
DAY_SECONDS = 86_400
FEW_DELIVERIES = 10  # below it, On-time % (10+ deliveries) stays blank

# The kind of every measure decides how it is compared, see validate.py:
#   count, amount : exact. BLANK and 0 mean the same: no rows
#   ratio         : not rounded. BLANK only if there is nothing to divide by
#   date, text    : exact
MEASURES: dict[str, str] = {
    "Orders": "count",
    "Orders %": "ratio",
    "Orders with items": "count",
    "First order date": "date",
    "Last order date": "date",
    "Orders per day": "ratio",
    "Item value": "amount",
    "Freight": "amount",
    "Freight %": "ratio",
    "Items": "count",
    "Average order value": "ratio",
    "Average item price": "ratio",
    "Average item weight": "ratio",
    "Item value previous year": "amount",
    "Item value vs previous year %": "ratio",
    "Orders previous year": "count",
    "Orders vs previous year %": "ratio",
    "Delivered orders": "count",
    "Late orders": "count",
    "On-time %": "ratio",
    "Late %": "ratio",
    "Average delivery days": "ratio",
    "Average days late": "ratio",
    "Average approval days": "ratio",
    "Average handling days": "ratio",
    "Average transit days": "ratio",
    "Measured orders": "count",
    "Average promised days": "ratio",
    "Average days vs promise": "ratio",
    "On-time % (10+ deliveries)": "ratio",
    "Reviews": "count",
    "Average review score": "ratio",
    "Customers": "count",
    "Repeat customers": "count",
    "Repeat customer %": "ratio",
    "Orders per customer": "ratio",
    "Item value per customer": "ratio",
    "First orders": "count",
    "Repeat orders": "count",
    "Repeat order %": "ratio",
    "Payments": "count",
    "Payment value": "amount",
    "Payment value %": "ratio",
    "Average installments": "ratio",
    "Sellers": "count",
    "Dataset label": "text",
}
# Months and states without any row must not appear in a visual. This one is never blank.
ALWAYS_THERE = "Dataset label"


@dataclass(frozen=True)
class Filter:
    """Keeps the rows with one of ``values``; for ``Date[Date]``, first to last day."""

    column: str
    values: tuple[Any, ...]

    @property
    def table(self) -> str:
        return self.column.split("[")[0]

    def keeps(self, row: Row) -> bool:
        value = row[self.column]
        if self.column == "Date[Date]":
            return bool(self.values[0] <= value <= self.values[1])
        return value in self.values


@dataclass
class Model:
    """The tables of the Power BI model, as they must be after a refresh.

    Every row has the columns of its own table and of the tables that filter it, by
    their names in Power BI, such as ``Customer[Customer state]``.
    """

    dates: list[Row]
    customers: list[Row]
    sellers: list[Row]
    products: list[Row]
    orders: list[Row]
    items: list[Row]
    payments: list[Row]
    reviews: list[Row]
    label: str
    schema: str
    first_day: date = field(init=False)
    last_day: date = field(init=False)
    _details: dict[str, dict[int, list[Row]]] = field(init=False)

    def __post_init__(self) -> None:
        days = [row["Orders[Purchase date]"] for row in self.orders]
        self.first_day, self.last_day = min(days), max(days)
        self._details = {}
        for name, rows in (
            ("Items", self.items),
            ("Payments", self.payments),
            ("Reviews", self.reviews),
        ):
            by_order: dict[int, list[Row]] = defaultdict(list)
            for row in rows:
                by_order[row[f"{name}[Order key]"]].append(row)
            self._details[name] = by_order

    def table(self, name: str) -> list[Row]:
        rows = {
            "Date": self.dates,
            "Customer": self.customers,
            "Seller": self.sellers,
            "Product": self.products,
            "Orders": self.orders,
            "Items": self.items,
            "Payments": self.payments,
            "Reviews": self.reviews,
        }
        if name == "Data source":
            return [{"Data source[Schema]": self.schema, "Data source[Label]": self.label}]
        return rows[name]

    def details(self, name: str, order: Row) -> list[Row]:
        return self._details[name].get(order["Orders[Order key]"], [])


def _parse(value: Any, kind: str) -> Any:
    if value is None:
        return None
    if kind == "decimal":
        return Decimal(value)
    if kind == "date":
        return date.fromisoformat(value)
    if kind == "datetime":
        return datetime.fromisoformat(value)
    return value


def source_rows(table: Mapping[str, Any]) -> list[Row]:
    """The rows of one table of the sample file, with typed values."""
    columns = [(column["name"], column["type"]) for column in table["columns"]]
    return [
        {name: _parse(value, kind) for (name, kind), value in zip(columns, row, strict=True)}
        for row in table["rows"]
    ]


def build_model(sample: Mapping[str, Any]) -> Model:
    """The model tables from the rows of the warehouse."""
    source = {name: source_rows(table) for name, table in sample["tables"].items()}
    dates = {row["full_date"]: _date(row) for row in source["dim_date"]}
    people = {row["customer_key"]: row["customer_unique_id"] for row in source["dim_customer"]}
    customers = {
        row["customer_key"]: {
            "Customer[Customer key]": row["customer_key"],
            "Customer[Person ID]": row["customer_unique_id"],
            "Customer[Customer city]": row["city"],
            "Customer[Customer state]": row["state"] or UNKNOWN,
        }
        for row in source["dim_customer"]
    }
    sellers = {
        row["seller_key"]: {
            "Seller[Seller key]": row["seller_key"],
            "Seller[Seller ID]": row["seller_id"],
            "Seller[Seller city]": row["city"],
            "Seller[Seller state]": row["state"] or UNKNOWN,
        }
        for row in source["dim_seller"]
    }
    products = {
        row["product_key"]: {
            "Product[Product key]": row["product_key"],
            "Product[Product ID]": row["product_id"],
            "Product[Category]": row["category_name_english"],
            "Product[Weight g]": row["weight_g"],
        }
        for row in source["dim_product"]
    }
    measures = {row["order_key"]: row for row in source["order_measures"]}
    numbers: dict[str, int] = defaultdict(int)
    orders: dict[int, Row] = {}
    for fact in sorted(source["fact_orders"], key=lambda r: (r["purchase_ts"], r["order_id"])):
        person = people[fact["customer_key"]]
        numbers[person] += 1
        row = measures[fact["order_key"]]
        orders[fact["order_key"]] = {
            **dates[row["purchase_date"]],
            **customers[fact["customer_key"]],
            "Orders[Order key]": fact["order_key"],
            "Orders[Customer key]": fact["customer_key"],
            "Orders[Person ID]": person,
            "Orders[Purchase date]": row["purchase_date"],
            "Orders[Purchase time]": fact["purchase_ts"],
            "Orders[Order ID]": fact["order_id"],
            "Orders[Order status]": row["order_status"],
            "Orders[Delivery result]": row["delivery_result"],
            "Orders[Delivery result order]": row["delivery_result_order"],
            "Orders[Is delivered]": fact["is_delivered"],
            "Orders[Is late]": fact["is_late"],
            "Orders[Delivery days]": row["delivery_days"],
            "Orders[Days vs promise]": row["delivery_vs_estimate_days"],
            "Orders[Days late]": row["days_late"],
            "Orders[Promised days]": (fact["estimated_delivery_date"] - row["purchase_date"]).days,
            "Orders[Approval seconds]": row["approval_seconds"],
            "Orders[Handling seconds]": row["handling_seconds"],
            "Orders[Transit seconds]": row["transit_seconds"],
            "Orders[Order item value]": row["item_value"],
            "Orders[Order freight]": row["freight_value"],
            "Orders[Review count]": row["reviews"],
            "Orders[Review score total]": int(row["review_score_total"]),
            "Orders[Order number of customer]": numbers[person],
            "Orders[Order type]": "First order" if numbers[person] == 1 else "Repeat order",
        }
    return Model(
        dates=list(dates.values()),
        customers=list(customers.values()),
        sellers=list(sellers.values()),
        products=list(products.values()),
        orders=list(orders.values()),
        items=[
            {
                **orders[row["order_key"]],
                **sellers[row["seller_key"]],
                **products[row["product_key"]],
                "Items[Order key]": row["order_key"],
                "Items[Item number]": row["order_item_id"],
                "Items[Product key]": row["product_key"],
                "Items[Seller key]": row["seller_key"],
                "Items[Price]": row["price"],
                "Items[Freight]": row["freight_value"],
            }
            for row in source["fact_order_items"]
        ],
        payments=[
            {
                **orders[row["order_key"]],
                "Payments[Order key]": row["order_key"],
                "Payments[Payment number]": row["payment_sequential"],
                "Payments[Payment type]": row["payment_type"],
                "Payments[Installments]": row["payment_installments"],
                "Payments[Payment amount]": row["payment_value"],
            }
            for row in source["fact_payments"]
        ],
        reviews=[
            {
                **orders[row["order_key"]],
                "Reviews[Order key]": row["order_key"],
                "Reviews[Score]": row["review_score"],
            }
            for row in source["fact_reviews"]
        ],
        label=sample["dataset"],
        schema=sample["schema"],
    )


def _date(row: Row) -> Row:
    return {
        "Date[Date]": row["full_date"],
        "Date[Year]": row["year"],
        "Date[Quarter]": f"{row['year']} Q{row['quarter']}",
        "Date[Month]": row["calendar_month"],
        "Date[Month name]": row["month_name"],
        "Date[Weekday]": row["day_name"][:3],
        "Date[Weekday number]": row["day_of_week"],
    }


# ------------------------------------------------------------------ measures
DETAIL_TABLES = {"Items": "Items", "Seller": "Items", "Product": "Items"} | {
    name: name for name in ("Payments", "Reviews")
}


@dataclass
class Selection:
    """The orders, items, payments and reviews that a combination of filters keeps."""

    orders: list[Row]
    items: list[Row]
    payments: list[Row]
    reviews: list[Row]


def select(
    model: Model, filters: Iterable[Filter], days: frozenset[date] | None = None
) -> Selection:
    """What the filters keep. ``days`` replaces every filter on Date."""
    on_order: list[Filter] = []
    on_detail: dict[str, list[Filter]] = {"Items": [], "Payments": [], "Reviews": []}
    for item in filters:
        if item.table in DETAIL_TABLES:
            on_detail[DETAIL_TABLES[item.table]].append(item)
        elif item.table != "Date" or days is None:
            on_order.append(item)
    kept = Selection([], [], [], [])
    for order in model.orders:
        if days is not None and order["Orders[Purchase date]"] not in days:
            continue
        if not all(item.keeps(order) for item in on_order):
            continue
        details = {
            name: [row for row in model.details(name, order) if all(f.keeps(row) for f in wanted)]
            for name, wanted in on_detail.items()
        }
        if any(wanted and not details[name] for name, wanted in on_detail.items()):
            continue
        kept.orders.append(order)
        kept.items += details["Items"]
        kept.payments += details["Payments"]
        kept.reviews += details["Reviews"]
    return kept


def _without(model: Model, filters: Sequence[Filter], column: str, rows: Selection) -> Selection:
    """The selection if nothing filters ``column``. ``rows`` is the one with all filters."""
    others = [item for item in filters if item.column != column]
    return select(model, others) if len(others) < len(filters) else rows


def _ratio(total: Any, count: Any) -> Fraction | None:
    return Fraction(total) / Fraction(count) if count else None


def _average(rows: Sequence[Row], column: str, divisor: int = 1) -> Fraction | None:
    values = [row[column] for row in rows if row[column] is not None]
    return _ratio(sum(values), len(values) * divisor)


def _total(rows: Sequence[Row], column: str) -> Decimal:
    return sum((row[column] for row in rows), Decimal(0))


def _change(now: Any, before: Any) -> Fraction | None:
    return Fraction(now) / Fraction(before) - 1 if before else None


def previous_days(model: Model, filters: Sequence[Filter]) -> frozenset[date] | None:
    """The selected days up to the last order, one year earlier.

    ``None`` unless all of them are inside the data: a shorter period would make the
    comparison look better or worse than it is.
    """
    on_date = [item for item in filters if item.table == "Date"]
    chosen = [
        row["Date[Date]"]
        for row in model.dates
        if row["Date[Date]"] <= model.last_day and all(item.keeps(row) for item in on_date)
    ]
    earlier = {_year_before(day) for day in chosen}
    if not earlier or min(earlier) < model.first_day:
        return None
    return frozenset(earlier)


def _year_before(day: date) -> date:
    if (day.month, day.day) == (2, 29):
        day -= timedelta(days=1)
    return day.replace(year=day.year - 1)


def recalculate(model: Model, filters: Sequence[Filter] = ()) -> dict[str, Value]:
    """The value of every measure in ``MEASURES`` for these filters."""
    rows = select(model, filters)
    orders, items, payments, reviews = rows.orders, rows.items, rows.payments, rows.reviews
    any_status = _without(model, filters, "Orders[Order status]", rows)
    any_payment = _without(model, filters, "Payments[Payment type]", rows)
    delivered = [row for row in orders if row["Orders[Is delivered]"] == 1]
    late = [row for row in delivered if row["Orders[Is late]"] == 1]
    measured = [row for row in orders if row["Orders[Handling seconds]"] is not None]
    with_items = {row["Items[Order key]"] for row in items}
    days = [row["Orders[Purchase date]"] for row in orders]
    per_person: dict[str, int] = defaultdict(int)
    for row in orders:
        per_person[row["Orders[Person ID]"]] += 1
    repeat_customers = sum(count > 1 for count in per_person.values())
    repeat_orders = sum(row["Orders[Order type]"] == "Repeat order" for row in orders)
    item_value, freight = _total(items, "Items[Price]"), _total(items, "Items[Freight]")
    paid = _total(payments, "Payments[Payment amount]")
    on_time = _ratio(len(delivered) - len(late), len(delivered))

    earlier = previous_days(model, filters)
    before = None if earlier is None else select(model, filters, earlier)
    value_before = None if before is None else _total(before.items, "Items[Price]")
    orders_before = None if before is None else len(before.orders)

    return {
        "Orders": len(orders),
        "Orders %": _ratio(len(orders), len(any_status.orders)) if orders else None,
        "Orders with items": len(with_items),
        "First order date": min(days, default=None),
        "Last order date": max(days, default=None),
        "Orders per day": _ratio(len(orders), (max(days) - min(days)).days + 1) if days else None,
        "Item value": item_value,
        "Freight": freight,
        "Freight %": _ratio(freight, item_value),
        "Items": len(items),
        "Average order value": _ratio(item_value, len(with_items)),
        "Average item price": _ratio(item_value, len(items)),
        "Average item weight": _average(items, "Product[Weight g]"),
        "Item value previous year": value_before,
        "Item value vs previous year %": _change(item_value, value_before),
        "Orders previous year": orders_before,
        "Orders vs previous year %": _change(len(orders), orders_before),
        "Delivered orders": len(delivered),
        "Late orders": len(late),
        "On-time %": on_time,
        "Late %": _ratio(len(late), len(delivered)),
        "Average delivery days": _average(delivered, "Orders[Delivery days]"),
        "Average days late": _average(late, "Orders[Days vs promise]"),
        "Average approval days": _average(measured, "Orders[Approval seconds]", DAY_SECONDS),
        "Average handling days": _average(measured, "Orders[Handling seconds]", DAY_SECONDS),
        "Average transit days": _average(measured, "Orders[Transit seconds]", DAY_SECONDS),
        "Measured orders": len(measured),
        "Average promised days": _average(delivered, "Orders[Promised days]"),
        "Average days vs promise": _average(delivered, "Orders[Days vs promise]"),
        "On-time % (10+ deliveries)": on_time if len(delivered) >= FEW_DELIVERIES else None,
        "Reviews": len(reviews),
        "Average review score": _average(reviews, "Reviews[Score]"),
        "Customers": len(per_person),
        "Repeat customers": repeat_customers,
        "Repeat customer %": _ratio(repeat_customers, len(per_person)),
        "Orders per customer": _ratio(len(orders), len(per_person)),
        # No items give no value, as for Item value itself.
        "Item value per customer": _ratio(item_value, len(per_person)) if items else None,
        "First orders": len(orders) - repeat_orders,
        "Repeat orders": repeat_orders,
        "Repeat order %": _ratio(repeat_orders, len(orders)),
        "Payments": len(payments),
        "Payment value": paid,
        "Payment value %": (
            _ratio(paid, _total(any_payment.payments, "Payments[Payment amount]"))
            if payments
            else None
        ),
        "Average installments": _average(payments, "Payments[Installments]"),
        "Sellers": len({row["Items[Seller key]"] for row in items}),
        "Dataset label": model.label,
    }


def group_values(model: Model, columns: Sequence[str]) -> list[tuple[Any, ...]]:
    """Every combination of values that a visual with these columns could show."""
    combinations: list[tuple[Any, ...]] = [()]
    by_table: dict[str, list[str]] = {}
    for column in columns:
        by_table.setdefault(column.split("[")[0], []).append(column)
    if [column for names in by_table.values() for column in names] != list(columns):
        raise ValueError("Columns of the same table must stand together")
    for name, names in by_table.items():
        found = sorted({tuple(row[c] for c in names) for row in model.table(name)}, key=str)
        combinations = [left + right for left in combinations for right in found]
    return combinations


def is_empty(values: Mapping[str, Value]) -> bool:
    """Whether a visual leaves out the row, because every measure is blank."""
    return all(
        value is None or (value == 0 and MEASURES[name] in {"count", "amount"})
        for name, value in values.items()
        if name != ALWAYS_THERE
    )
