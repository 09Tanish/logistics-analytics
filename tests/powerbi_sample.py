"""What export_sample.py writes, made from the committed CSV files instead of a database.

The rows of the KPI views come from the committed report, which MySQL and TiDB must
reproduce in CI. So the tests compare with real SQL answers without a server.
"""

from __future__ import annotations

import csv
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import kpi_model
from olist_analytics.quality import dataset_label

INTEGERS = [
    "orders",
    "delivered_orders",
    "late_orders",
    "measured_orders",
    "reviews",
    "items",
    "payments",
    "sort_order",
]


def _csv(folder: Path, name: str) -> list[dict[str, Any]]:
    with (folder / f"olist_{name}_dataset.csv").open(encoding="utf-8-sig", newline="") as handle:
        return [{k: v or None for k, v in row.items()} for row in csv.DictReader(handle)]


def _table(types: dict[str, str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "columns": [{"name": name, "type": kind} for name, kind in types.items()],
        "rows": [[row[name] for name in types] for row in rows],
    }


def _kpi_type(column: str) -> str:
    if column in INTEGERS:
        return "int"
    if column.endswith("_date"):
        return "date"
    return "decimal" if re.search(r"_pct$|_value$|^avg_", column) else "text"


def kpi_views(report: str) -> dict[str, dict[str, Any]]:
    """The tables of docs/reports/kpi_report_synthetic.md."""
    views = {}
    for name, text in re.findall(r"^## `(\w+)`\n\n((?:\|.*\n)+)", report, flags=re.M):
        lines = [line.strip("| \n").split(" | ") for line in text.splitlines()]
        lines = [[cell.strip() for cell in line] for line in lines]
        header, rows = lines[0], lines[2:]
        if name == "kpi_overview":
            header, rows = [row[0] for row in rows], [[row[1] for row in rows]]
        types = {column: _kpi_type(column) for column in header}
        views[name] = _table(
            types,
            [
                {
                    c: int(v) if types[c] == "int" else v or None
                    for c, v in zip(header, row, strict=True)
                }
                for row in rows
            ],
        )
    return views


def build_sample(root: Path) -> dict[str, Any]:
    folder = root / "data" / "sample"
    facts = kpi_model.read_sample(folder)
    customers = {row["customer_id"]: row for row in _csv(folder, "customers")}
    sellers = {row["seller_id"]: row for row in _csv(folder, "sellers")}
    products = {row["product_id"]: row for row in _csv(folder, "products")}
    source = {row["order_id"]: row for row in _csv(folder, "orders")}
    lines = {(r["order_id"], int(r["order_item_id"])): r for r in _csv(folder, "order_items")}
    keys = {
        name: {key: number for number, key in enumerate(sorted(rows), 1)}
        for name, rows in (
            ("customer", customers),
            ("seller", sellers),
            ("product", products),
            ("order", source),
        )
    }
    categories = {
        lines[item["order"]["order_id"], item["order_item_id"]]["product_id"]: item["category"]
        for item in facts.items
    }
    measures, orders = [], []
    for order in facts.orders:
        raw = source[order["order_id"]]
        late_by, stages = order["late_by"], order["stages"] or [None] * 3
        money = kpi_model._money(order["items"])
        rank, result = kpi_model._delivery_result(order)
        days = order["delivery_days"]
        measures.append(
            {
                "order_key": keys["order"][order["order_id"]],
                "purchase_date": order["date"].isoformat(),
                "order_status": order["status"],
                "delivery_days": None if days is None else str(days),
                "delivery_vs_estimate_days": late_by,
                "days_late": late_by if late_by and late_by > 0 else None,
                "delivery_result_order": rank,
                "delivery_result": result,
                "approval_seconds": stages[0] if stages[0] is None else int(stages[0]),
                "handling_seconds": stages[1] if stages[1] is None else int(stages[1]),
                "transit_seconds": stages[2] if stages[2] is None else int(stages[2]),
                "item_value": str(money["item_value"]),
                "freight_value": str(money["freight_value"]),
                "reviews": len(order["scores"]),
                "review_score_total": str(sum(order["scores"])),
            }
        )
        orders.append(
            {
                "order_key": keys["order"][order["order_id"]],
                "order_id": order["order_id"],
                "customer_key": keys["customer"][raw["customer_id"]],
                "purchase_ts": raw["order_purchase_timestamp"].replace(" ", "T"),
                "estimated_delivery_date": raw["order_estimated_delivery_date"][:10],
                "is_delivered": int(late_by is not None),
                "is_late": None if late_by is None else int(late_by > 0),
            }
        )
    first = min(order["date"] for order in facts.orders)
    last = max(date.fromisoformat(order["estimated_delivery_date"]) for order in orders)
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    tables = {
        "order_measures": _table(
            {
                "order_key": "int",
                "purchase_date": "date",
                "order_status": "text",
                "delivery_days": "decimal",
                "delivery_vs_estimate_days": "int",
                "days_late": "int",
                "delivery_result_order": "int",
                "delivery_result": "text",
                "approval_seconds": "int",
                "handling_seconds": "int",
                "transit_seconds": "int",
                "item_value": "decimal",
                "freight_value": "decimal",
                "reviews": "int",
                "review_score_total": "decimal",
            },
            measures,
        ),
        "fact_orders": _table(
            {
                "order_key": "int",
                "order_id": "text",
                "customer_key": "int",
                "purchase_ts": "datetime",
                "estimated_delivery_date": "date",
                "is_delivered": "flag",
                "is_late": "flag",
            },
            orders,
        ),
        "fact_order_items": _table(
            {
                "order_key": "int",
                "order_item_id": "int",
                "product_key": "int",
                "seller_key": "int",
                "price": "decimal",
                "freight_value": "decimal",
            },
            [
                {
                    "order_key": keys["order"][row["order_id"]],
                    "order_item_id": number,
                    "product_key": keys["product"][row["product_id"]],
                    "seller_key": keys["seller"][row["seller_id"]],
                    "price": row["price"],
                    "freight_value": row["freight_value"],
                }
                for (_, number), row in lines.items()
            ],
        ),
        "fact_payments": _table(
            {
                "order_key": "int",
                "payment_sequential": "int",
                "payment_type": "text",
                "payment_installments": "int",
                "payment_value": "decimal",
            },
            [
                {
                    **row,
                    "order_key": keys["order"][row["order"]["order_id"]],
                    "payment_value": str(row["payment_value"]),
                }
                for row in facts.payments
            ],
        ),
        "fact_reviews": _table(
            {"order_key": "int", "review_score": "int"},
            [
                {"order_key": keys["order"][order["order_id"]], "review_score": score}
                for order in facts.orders
                for score in order["scores"]
            ],
        ),
        "dim_customer": _table(
            {"customer_key": "int", "customer_unique_id": "text", "city": "text", "state": "text"},
            [
                {
                    "customer_key": keys["customer"][key],
                    "customer_unique_id": row["customer_unique_id"],
                    "city": row["customer_city"],
                    "state": row["customer_state"],
                }
                for key, row in customers.items()
            ],
        ),
        "dim_seller": _table(
            {"seller_key": "int", "seller_id": "text", "city": "text", "state": "text"},
            [
                {
                    "seller_key": keys["seller"][key],
                    "seller_id": key,
                    "city": row["seller_city"],
                    "state": row["seller_state"],
                }
                for key, row in sellers.items()
            ],
        ),
        "dim_product": _table(
            {
                "product_key": "int",
                "product_id": "text",
                "category_name_english": "text",
                "weight_g": "int",
            },
            [
                {
                    "product_key": keys["product"][key],
                    "product_id": key,
                    "category_name_english": categories.get(key, "unknown"),
                    "weight_g": row["product_weight_g"] and int(row["product_weight_g"]),
                }
                for key, row in products.items()
            ],
        ),
        "dim_date": _table(
            {
                "full_date": "date",
                "year": "int",
                "quarter": "int",
                "month": "int",
                "month_name": "text",
                "calendar_month": "text",
                "day_of_week": "int",
                "day_name": "text",
            },
            [
                {
                    "full_date": day.isoformat(),
                    "year": day.year,
                    "quarter": (day.month + 2) // 3,
                    "month": day.month,
                    "month_name": f"{day:%B}",
                    "calendar_month": f"{day:%Y-%m}",
                    "day_of_week": day.isoweekday(),
                    "day_name": f"{day:%A}",
                }
                for day in days
            ],
        ),
    }
    report = root / "docs" / "reports" / "kpi_report_synthetic.md"
    return {
        "dataset": dataset_label(True),
        "schema": "olist_test_warehouse",
        "tables": tables,
        "kpis": kpi_views(report.read_text(encoding="utf-8")),
    }
