"""Punctuality, delivery time, freight and what late delivery means for reviews."""

from __future__ import annotations

import pandas as pd

from olist_analytics.eda.data_loader import Dataset
from olist_analytics.eda.statistical_analysis import wilson_interval

SECONDS_PER_DAY = 86_400


def delivered_orders(data: Dataset) -> pd.DataFrame:
    """Delivered orders, as the KPI views define them."""
    return data.orders[data.orders["is_delivered"] == 1]


def with_interval(kpis: pd.DataFrame) -> pd.DataFrame:
    """Add the 95 % interval of ``on_time_pct``, in per cent."""
    on_time = kpis["delivered_orders"] - kpis["late_orders"]
    interval = 100 * wilson_interval(on_time, kpis["delivered_orders"])
    return kpis.assign(on_time_low=interval["low"], on_time_high=interval["high"])


def by_result(data: Dataset) -> pd.DataFrame:
    """``kpi_by_delivery_result``, from early to late."""
    return data.kpis["kpi_by_delivery_result"].sort_values("sort_order", ignore_index=True)


def by_state(data: Dataset) -> pd.DataFrame:
    """``kpi_by_customer_state`` with intervals, most orders first."""
    return with_interval(
        data.kpis["kpi_by_customer_state"].sort_values(
            ["orders", "customer_state"], ascending=[False, True], ignore_index=True
        )
    )


def stages_by_month(data: Dataset) -> pd.DataFrame:
    """``kpi_delivery_stages_by_month`` in order."""
    return data.kpis["kpi_delivery_stages_by_month"].sort_values(
        "calendar_month", key=lambda column: column.astype(str), ignore_index=True
    )


def promise_accuracy(data: Dataset) -> pd.DataFrame:
    """Promised and actual days, and the days in between, of delivered orders."""
    orders = delivered_orders(data)
    return pd.DataFrame(
        {
            "promised_days": orders["promised_days"],
            # The same calendar-day definition as is_late, unlike delivery_days (hours).
            "actual_days": orders["promised_days"] + orders["delivery_vs_estimate_days"],
            "days_vs_promise": orders["delivery_vs_estimate_days"],
            "is_late": orders["is_late"],
        }
    )


def by_punctuality(data: Dataset) -> pd.DataFrame:
    """On-time and late orders side by side: freight, time and review score (medians)."""
    orders = delivered_orders(data)
    rows = []
    for label, flag in (("On time", 0), ("Late", 1)):
        group = orders[orders["is_late"] == flag]
        rows.append(
            {
                "group": label,
                "orders": len(group),
                "median_freight": group["freight_value"].median(),
                "median_delivery_days": group["delivery_days"].median(),
                "median_handling_days": group["handling_seconds"].median() / SECONDS_PER_DAY,
                "median_transit_days": group["transit_seconds"].median() / SECONDS_PER_DAY,
                "median_promised_days": group["promised_days"].median(),
                "mean_review_score": group["review_score"].mean(),
            }
        )
    return pd.DataFrame(rows)


def by_freight(data: Dataset, groups: int = 5) -> pd.DataFrame:
    """Delivered orders in equally large groups from cheap to expensive freight."""
    orders = delivered_orders(data)
    orders = orders[orders["items"] > 0]
    columns = ["freight", "orders", "median_freight", "median_delivery_days", "late_pct"]
    if orders["freight_value"].nunique() < groups:
        return pd.DataFrame(columns=columns)
    band = pd.qcut(orders["freight_value"], groups, duplicates="drop")
    found = orders.groupby(band, observed=True).agg(
        orders=("order_key", "size"),
        median_freight=("freight_value", "median"),
        median_delivery_days=("delivery_days", "median"),
        late_pct=("is_late", lambda late: 100 * late.mean()),
    )
    edges = found.index.categories
    labels = [f"{max(edge.left, 0):.2f} to {edge.right:.2f}" for edge in edges]
    return found.reset_index(drop=True).assign(freight=labels)[columns]
