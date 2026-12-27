"""Do the rows that the analysis works on add up to the KPI views?

The views stay the only definition of a KPI, and the report shows their values. This
module adds up the loaded rows once more in pandas. If a row was lost or doubled on the
way, or a type was read wrongly, the totals differ and no report is written.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from olist_analytics.eda.data_loader import Dataset

SECONDS_PER_DAY = 86_400


@dataclass(frozen=True, slots=True)
class Reconciled:
    view: str
    rows: int
    values: int
    differences: tuple[str, ...]


def reconcile(data: Dataset) -> list[Reconciled]:
    """Compare every KPI view with its recalculation, value by value."""
    keys_and_frames: dict[str, tuple[list[str], pd.DataFrame]] = {
        "kpi_overview": ([], _overview(data)),
        "kpi_by_month": (["calendar_month"], _orders_by(data, "calendar_month")),
        "kpi_by_customer_state": (["customer_state"], _orders_by(data, "customer_state")),
        "kpi_delivery_stages_by_month": (["calendar_month"], _stages(data)),
        "kpi_by_route": (
            ["seller_state", "customer_state"],
            _items_by(data, ["seller_state", "customer_state"]),
        ),
        "kpi_by_seller": (["seller_id"], _items_by(data, ["seller_id"])),
        "kpi_by_category": (["category"], _categories(data)),
        "kpi_by_delivery_result": (["delivery_result"], _orders_by(data, "delivery_result")),
        "kpi_by_payment_type": (["payment_type"], _payments(data)),
        "kpi_by_order_status": (["order_status"], _orders_by(data, "order_status")),
    }
    return [
        _compare(view, data.kpis[view], frame, keys)
        for view, (keys, frame) in keys_and_frames.items()
    ]


def _compare(view: str, sql: pd.DataFrame, own: pd.DataFrame, keys: list[str]) -> Reconciled:
    shared = [
        name
        for name in sql.columns
        if name in own.columns and name not in keys and pd.api.types.is_numeric_dtype(sql[name])
    ]
    if keys:
        sql, own = (
            frame.astype(dict.fromkeys(keys, str)).set_index(keys).sort_index()
            for frame in (sql, own)
        )
        if list(sql.index) != list(own.index):
            return Reconciled(view, len(sql), 0, ("different rows",))
    differences = []
    for name in shared:
        expected = sql[name].to_numpy(dtype=float)
        found = own[name].to_numpy(dtype=float)
        # A view rounds its ratios once, at the end: half a unit of its last digit.
        tolerance = 0.5 * 10.0 ** -_digits(name) + 1e-6
        same = np.isclose(expected, found, rtol=0, atol=tolerance, equal_nan=True)
        if not same.all():
            differences.append(f"{name} ({int((~same).sum())} rows)")
    return Reconciled(view, len(sql), len(shared) * len(sql), tuple(differences))


def _digits(column: str) -> int:
    """Decimal places of a column of a KPI view. Counts and money must match exactly."""
    if column.endswith("_pct"):
        return 1
    if column == "avg_item_weight_g":
        return 0
    return 2 if column.startswith("avg_") else 6


def _percent(part: pd.Series, whole: pd.Series) -> pd.Series:
    return 100 * part / whole.where(whole != 0)


def _order_kpis(orders: pd.DataFrame, group: Callable[[pd.DataFrame], object]) -> pd.DataFrame:
    late = orders["is_late"] == 1
    marked = orders.assign(
        late=late,
        days_late=orders["delivery_vs_estimate_days"].where(late),
        approval_days=orders["approval_seconds"] / SECONDS_PER_DAY,
        handling_days=orders["handling_seconds"] / SECONDS_PER_DAY,
        transit_days=orders["transit_seconds"] / SECONDS_PER_DAY,
    )
    found = marked.groupby(group(marked), observed=True).agg(
        orders=("order_key", "size"),
        delivered_orders=("is_delivered", "sum"),
        late_orders=("late", "sum"),
        avg_delivery_days=("delivery_days", "mean"),
        avg_days_late=("days_late", "mean"),
        avg_approval_days=("approval_days", "mean"),
        avg_handling_days=("handling_days", "mean"),
        avg_transit_days=("transit_days", "mean"),
        measured_orders=("transit_days", "count"),
        item_value=("item_value", "sum"),
        freight_value=("freight_value", "sum"),
        reviews=("reviews", "sum"),
        scores=("review_score_total", "sum"),
    )
    return found.assign(
        on_time_pct=_percent(
            found["delivered_orders"] - found["late_orders"], found["delivered_orders"]
        ),
        freight_pct=_percent(found["freight_value"], found["item_value"]),
        orders_pct=100 * found["orders"] / len(orders),
        avg_review_score=found["scores"] / found["reviews"].where(found["reviews"] > 0),
    )


def _overview(data: Dataset) -> pd.DataFrame:
    return _order_kpis(data.orders, lambda frame: np.zeros(len(frame), dtype=int))


def _orders_by(data: Dataset, key: str) -> pd.DataFrame:
    return _order_kpis(data.orders, lambda frame: frame[key]).rename_axis(key).reset_index()


def _stages(data: Dataset) -> pd.DataFrame:
    return _orders_by(data, "calendar_month")


def _items_by(data: Dataset, keys: list[str]) -> pd.DataFrame:
    """An order counts once per group, however many of its items belong to it."""
    items = data.items.astype(dict.fromkeys(keys, str))
    per_order = items.drop_duplicates([*keys, "order_key"])[[*keys, "order_key"]]
    own = [name for name in data.orders.columns if name not in keys]
    orders = per_order.merge(data.orders[own], on="order_key", validate="many_to_one")
    kpis = _order_kpis(orders, lambda frame: [frame[key] for key in keys])
    money = items.groupby(keys, observed=True).agg(
        items=("price", "size"),
        item_value=("price", "sum"),
        freight_value=("freight_value", "sum"),
    )
    kpis = kpis.drop(columns=["item_value", "freight_value"]).join(money)
    kpis["freight_pct"] = _percent(kpis["freight_value"], kpis["item_value"])
    return kpis.rename_axis(keys).reset_index()


def _categories(data: Dataset) -> pd.DataFrame:
    found = data.items.groupby("category", observed=True).agg(
        orders=("order_key", "nunique"),
        items=("price", "size"),
        item_value=("price", "sum"),
        freight_value=("freight_value", "sum"),
        avg_item_weight_g=("weight_g", "mean"),
    )
    found["freight_pct"] = _percent(found["freight_value"], found["item_value"])
    return found.reset_index()


def _payments(data: Dataset) -> pd.DataFrame:
    found = data.payments.groupby("payment_type", observed=True).agg(
        orders=("order_key", "nunique"),
        payments=("payment_value", "size"),
        payment_value=("payment_value", "sum"),
        avg_installments=("payment_installments", "mean"),
    )
    found["payment_value_pct"] = 100 * found["payment_value"] / found["payment_value"].sum()
    return found.reset_index()
