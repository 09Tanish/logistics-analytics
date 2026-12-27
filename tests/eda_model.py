"""The analysis data once more, from the synthetic CSV files instead of a database.

The database test compares the loader with it. The unit tests of the analysis use it to
run without a database.
"""

from __future__ import annotations

import csv
from pathlib import Path
from statistics import median
from typing import Any

import pandas as pd

import kpi_model
from olist_analytics.eda.data_loader import Dataset, make_dataset
from olist_analytics.warehouse import KPI_VIEWS


def _csv(folder: Path, name: str) -> list[dict[str, str]]:
    with (folder / f"{name}.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def sample_dataset(folder: Path) -> Dataset:
    """What ``load_dataset`` returns for the sample, except for its table profiles."""
    facts = kpi_model.read_sample(folder)
    buyers = {c["customer_id"]: c for c in _csv(folder, "olist_customers_dataset")}
    sellers = {s["seller_id"]: s for s in _csv(folder, "olist_sellers_dataset")}
    products = {p["product_id"]: p for p in _csv(folder, "olist_products_dataset")}
    source = {o["order_id"]: o for o in _csv(folder, "olist_orders_dataset")}
    lines = {
        (i["order_id"], int(i["order_item_id"])): i
        for i in _csv(folder, "olist_order_items_dataset")
    }
    places: dict[str, list[tuple[float, float]]] = {}
    for row in _csv(folder, "olist_geolocation_dataset"):
        spot = (float(row["geolocation_lat"]), float(row["geolocation_lng"]))
        places.setdefault(row["geolocation_zip_code_prefix"], []).append(spot)

    def position(zip_code: str) -> tuple[float | None, float | None]:
        found = sorted(set(places.get(zip_code, [])))
        if not found:
            return None, None
        return median(lat for lat, _ in found), median(lon for _, lon in found)

    results = {o["order_id"]: kpi_model._delivery_result(o) for o in facts.orders}
    paid: dict[str, Any] = {}
    for payment in facts.payments:
        order_id = payment["order"]["order_id"]
        paid[order_id] = paid.get(order_id, 0) + payment["payment_value"]
    numbers = {name: n for n, name in enumerate(sorted(source), 1)}  # like the surrogate keys
    orders = []
    for o in sorted(facts.orders, key=lambda o: o["order_id"]):
        raw = source[o["order_id"]]
        buyer = buyers[raw["customer_id"]]
        money = kpi_model._money(o["items"])
        late_by = o["late_by"]
        stages = o["stages"] or [None] * 3
        latitude, longitude = position(buyer["customer_zip_code_prefix"])
        orders.append(
            {
                "order_key": numbers[o["order_id"]],
                "customer_unique_id": buyer["customer_unique_id"],
                "purchase_date": o["date"],
                "purchase_ts": raw["order_purchase_timestamp"],
                "calendar_month": o["month"],
                "customer_state": o["state"],
                "order_status": o["status"],
                "is_delivered": int(late_by is not None),
                "is_late": None if late_by is None else int(late_by > 0),
                "delivery_days": o["delivery_days"],
                "delivery_vs_estimate_days": late_by,
                "delivery_result_order": results[o["order_id"]][0],
                "delivery_result": results[o["order_id"]][1],
                "estimated_delivery_date": raw["order_estimated_delivery_date"],
                "approval_seconds": stages[0],
                "handling_seconds": stages[1],
                "transit_seconds": stages[2],
                "items": len(o["items"]),
                "sellers": len({i["seller_id"] for i in o["items"]}),
                "item_value": money["item_value"],
                "freight_value": money["freight_value"],
                "payment_value": paid.get(o["order_id"], 0),
                "reviews": len(o["scores"]),
                "review_score_total": sum(o["scores"]),
                "latitude": latitude,
                "longitude": longitude,
            }
        )
    product_numbers = {name: n for n, name in enumerate(sorted(products), 1)}
    items = []
    for i in sorted(facts.items, key=lambda i: (i["order"]["order_id"], i["order_item_id"])):
        product = products[lines[i["order"]["order_id"], i["order_item_id"]]["product_id"]]
        product_key = product_numbers[product["product_id"]]
        size = [product[f"product_{side}_cm"] for side in ("length", "height", "width")]
        latitude, longitude = position(sellers[i["seller_id"]]["seller_zip_code_prefix"])
        items.append(
            {
                "order_key": numbers[i["order"]["order_id"]],
                "order_item_id": i["order_item_id"],
                "product_key": product_key,
                "seller_id": i["seller_id"],
                "seller_state": i["seller_state"],
                "category": i["category"],
                "price": i["price"],
                "freight_value": i["freight_value"],
                "weight_g": i["weight_g"],
                "volume_cm3": int(size[0]) * int(size[1]) * int(size[2]) if all(size) else None,
                "seller_latitude": latitude,
                "seller_longitude": longitude,
            }
        )
    payments = [
        {
            "order_key": numbers[p["order"]["order_id"]],
            **{name: value for name, value in p.items() if name != "order"},
        }
        for p in sorted(
            facts.payments, key=lambda p: (p["order"]["order_id"], p["payment_sequential"])
        )
    ]
    kpis = kpi_model.kpis(facts)
    return make_dataset(
        pd.DataFrame(orders),
        pd.DataFrame(items),
        pd.DataFrame(payments),
        {view: pd.DataFrame(kpis[view]) for view in KPI_VIEWS},
        is_synthetic=True,
    )
