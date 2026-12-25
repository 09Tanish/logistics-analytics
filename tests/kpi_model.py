"""The KPIs once more, in plain Python with exact fractions.

It starts from orders, items, payments and reviews and shares no SQL and no rounding with
the views. The database tests compare every view with it. The browser tests use it to
make the data of a dashboard without a database.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from itertools import combinations_with_replacement, pairwise
from pathlib import Path
from typing import Any

Row = dict[str, Any]


@dataclass(frozen=True)
class Facts:
    orders: list[Row]  # see order()
    items: list[Row]
    payments: list[Row]

    def __post_init__(self) -> None:
        for item in self.items:
            item["order"]["items"].append(item)

    def months(self) -> list[str]:
        return sorted({o["month"] for o in self.orders})

    def of_months(self, first: str, last: str) -> tuple[list[Row], list[Row], list[Row]]:
        return (
            [o for o in self.orders if first <= o["month"] <= last],
            [i for i in self.items if first <= i["order"]["month"] <= last],
            [p for p in self.payments if first <= p["order"]["month"] <= last],
        )


def order(
    *,
    order_id: str,
    status: str,
    state: str | None,
    purchase: datetime,
    approved: datetime | None,
    handed_over: datetime | None,
    delivered: datetime | None,
    estimated: date,
) -> Row:
    arrived = delivered if status == "delivered" else None
    times: list[Any] = [purchase, approved, handed_over, arrived]
    seconds = (arrived - purchase).total_seconds() if arrived else 0
    record: Row = {
        "order_id": order_id,
        "date": purchase.date(),
        "month": purchase.strftime("%Y-%m"),
        "status": status,
        "state": state or "unknown",
        "delivery_days": arrived and _divide(seconds, 86400, 2),
        "late_by": arrived and (arrived.date() - estimated).days,
        "stages": all(times) and [(b - a).total_seconds() for a, b in pairwise(times)],
        "items": [],
        "scores": [],
    }
    return record


def read_sample(folder: Path) -> Facts:
    """The synthetic CSV files."""

    def rows(name: str) -> list[Row]:
        path = folder / f"{name}.csv"
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return [
                {column: value or None for column, value in row.items()}
                for row in csv.DictReader(handle)
            ]

    def moment(value: str | None) -> datetime | None:
        return datetime.fromisoformat(value) if value else None

    states = {c["customer_id"]: c["customer_state"] for c in rows("olist_customers_dataset")}
    sellers = {x["seller_id"]: x["seller_state"] for x in rows("olist_sellers_dataset")}
    english = {
        t["product_category_name"]: t["product_category_name_english"]
        for t in rows("product_category_name_translation")
    }
    products = {p["product_id"]: p for p in rows("olist_products_dataset")}
    orders = {
        o["order_id"]: order(
            order_id=o["order_id"],
            status=o["order_status"],
            state=states[o["customer_id"]],
            purchase=datetime.fromisoformat(o["order_purchase_timestamp"]),
            approved=moment(o["order_approved_at"]),
            handed_over=moment(o["order_delivered_carrier_date"]),
            delivered=moment(o["order_delivered_customer_date"]),
            estimated=datetime.fromisoformat(o["order_estimated_delivery_date"]).date(),
        )
        for o in rows("olist_orders_dataset")
    }
    for review in rows("olist_order_reviews_dataset"):
        orders[review["order_id"]]["scores"].append(int(review["review_score"]))
    items = []
    for i in rows("olist_order_items_dataset"):
        product = products[i["product_id"]]
        name = product["product_category_name"]
        weight = product["product_weight_g"]
        items.append(
            {
                "order": orders[i["order_id"]],
                "order_item_id": int(i["order_item_id"]),
                "seller_id": i["seller_id"],
                "seller_state": sellers[i["seller_id"]] or "unknown",
                "category": english.get(name, name) if name else "unknown",
                "weight_g": int(weight) if weight else None,
                "price": Decimal(i["price"]),
                "freight_value": Decimal(i["freight_value"]),
            }
        )
    payments = [
        {
            "order": orders[p["order_id"]],
            "payment_sequential": int(p["payment_sequential"]),
            "payment_type": p["payment_type"],
            "payment_installments": int(p["payment_installments"]),
            "payment_value": Decimal(p["payment_value"]),
        }
        for p in rows("olist_order_payments_dataset")
    ]
    return Facts(list(orders.values()), items, payments)


# ---------------------------------------------------------------- calculation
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


def _order_kpis(orders: list[Row], stages: Row | None = None) -> Row:
    return {
        **_punctuality(orders),
        "avg_delivery_days": _mean(o["delivery_days"] for o in orders),
        "avg_days_late": _mean(o["late_by"] for o in orders if (o["late_by"] or 0) > 0),
        **(stages or {}),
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


def _orders_of(lines: list[Row]) -> list[Row]:
    return list({line["order"]["order_id"]: line["order"] for line in lines}.values())


def kpis(facts: Facts, first: str = "", last: str = "9") -> dict[str, list[Row]]:
    """Every KPI view for the months ``first`` to ``last``."""
    every, items, payments = facts.of_months(first, last)
    paid = sum(p["payment_value"] for p in payments)
    stages = {
        "avg_approval_days": _stage(every, 0),
        "avg_handling_days": _stage(every, 1),
        "avg_transit_days": _stage(every, 2),
    }
    return {
        "kpi_overview": [
            {
                "first_order_date": min(o["date"] for o in every),
                "last_order_date": max(o["date"] for o in every),
                **_order_kpis(every, stages),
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
                **_punctuality(_orders_of(lines)),
                "avg_delivery_days": _mean(o["delivery_days"] for o in _orders_of(lines)),
                "avg_transit_days": _stage(_orders_of(lines), 2),
                "items": len(lines),
                **_money(lines),
            }
            for route, lines in _groups(items, lambda i: (i["seller_state"], i["order"]["state"]))
        ],
        "kpi_by_seller": [
            {
                "seller_id": seller_id,
                "seller_state": lines[0]["seller_state"],
                **_punctuality(_orders_of(lines)),
                "avg_handling_days": _stage(_orders_of(lines), 1),
                "items": len(lines),
                **_money(lines),
            }
            for seller_id, lines in _groups(items, lambda i: i["seller_id"])
        ],
        "kpi_by_category": [
            {
                "category": category,
                "orders": len(_orders_of(lines)),
                "items": len(lines),
                **_money(lines),
                "avg_item_weight_g": _mean((i["weight_g"] for i in lines), 0),
            }
            for category, lines in _groups(items, lambda i: i["category"])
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
                "orders": len(_orders_of(group)),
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


def details(facts: Facts) -> dict[str, list[Row]]:
    """Every detail view."""

    def about(o: Row) -> Row:
        return {
            "purchase_date": o["date"],
            "calendar_month": o["month"],
            "customer_state": o["state"],
            "order_status": o["status"],
            "delivery_result": _delivery_result(o)[1],
            "is_delivered": int(o["late_by"] is not None),
            "is_late": None if o["late_by"] is None else int(o["late_by"] > 0),
        }

    return {
        "detail_orders": [
            {
                "order_id": o["order_id"],
                **about(o),
                "delivery_days": o["delivery_days"],
                "delivery_vs_estimate_days": o["late_by"],
                "items": len(o["items"]),
                "item_value": _money(o["items"])["item_value"],
                "freight_value": _money(o["items"])["freight_value"],
                **_reviews([o]),
            }
            for o in facts.orders
        ],
        "detail_items": [
            {
                "order_id": i["order"]["order_id"],
                "order_item_id": i["order_item_id"],
                **about(i["order"]),
                "seller_id": i["seller_id"],
                "seller_state": i["seller_state"],
                "category": i["category"],
                "item_value": i["price"],
                "freight_value": i["freight_value"],
            }
            for i in facts.items
        ],
        "detail_payments": [
            {
                "order_id": p["order"]["order_id"],
                "payment_sequential": p["payment_sequential"],
                **about(p["order"]),
                "payment_type": p["payment_type"],
                "payment_installments": p["payment_installments"],
                "payment_value": p["payment_value"],
            }
            for p in facts.payments
        ],
    }


# ---------------------------------------------------------------- as in kpis.json
def export(facts: Facts) -> dict[str, Any]:
    """The parts ``kpis``, ``ranges`` and ``details`` of the dashboard's data file."""
    whole = kpis(facts)
    ranges: dict[str, Any] = {
        view: {"columns": list(rows[0]), "rows": {}}
        for view, rows in whole.items()
        if "calendar_month" not in rows[0]
    }
    for first, last in combinations_with_replacement(facts.months(), 2):
        found = kpis(facts, first, last)
        for view, table in ranges.items():
            table["rows"][f"{first}/{last}"] = _table(found[view])["rows"]
    named = {view: _table(rows) for view, rows in whole.items()}
    return {
        "kpis": {
            view: [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]
            for view, table in named.items()
        },
        "ranges": ranges,
        "details": {view: _table(rows) for view, rows in details(facts).items()},
    }


def _table(rows: list[Row]) -> dict[str, Any]:
    ordered = sorted((list(row.values()) for row in rows), key=lambda row: [str(v) for v in row])
    return {
        "columns": list(rows[0]) if rows else [],
        "rows": [[_json(value) for value in row] for row in ordered],
    }


def _json(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == int(value) else float(value)
    return value.isoformat() if isinstance(value, date) else value
