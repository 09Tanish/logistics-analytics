"""Orders and sales over time, by status and by size."""

from __future__ import annotations

import pandas as pd

from olist_analytics.eda.data_loader import Dataset

# A month with fewer orders than this part of the median month, at the start or end of
# the data, is where recording began or stopped. It is shown but not used for trends.
FULL_MONTH_SHARE = 0.25
HOUR_BLOCKS = ("0-3", "4-7", "8-11", "12-15", "16-19", "20-23")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def by_month(data: Dataset) -> pd.DataFrame:
    """``kpi_by_month`` in order, with a row for months without orders.

    ``full`` marks the months that trends may use.
    """
    kpis = data.kpis["kpi_by_month"].copy()
    kpis.index = pd.PeriodIndex(kpis["calendar_month"].astype(str), freq="M")
    kpis = kpis.sort_index()
    months = kpis.reindex(pd.period_range(kpis.index.min(), kpis.index.max(), freq="M"))
    counts = ["orders", "delivered_orders", "late_orders", "item_value", "freight_value", "reviews"]
    months[counts] = months[counts].fillna(0)
    months["calendar_month"] = months.index.astype(str)
    with_items = data.orders[data.orders["items"] > 0]
    average = with_items.groupby("calendar_month", observed=True)["item_value"].mean()
    months["avg_order_value"] = months["calendar_month"].map(average.to_dict()).astype(float)
    enough = months["orders"] >= FULL_MONTH_SHARE * months["orders"].median()
    # From the first to the last month with enough orders: a weak month in between stays.
    months["full"] = enough.cummax() & enough[::-1].cummax()[::-1]
    return months.reset_index(drop=True)


def by_year(data: Dataset) -> pd.DataFrame:
    """Orders and item value per calendar year, and how many of its months have orders."""
    months = by_month(data)
    months = months[months["orders"] > 0]
    years = months.groupby(months["calendar_month"].str[:4])
    return (
        years.agg(
            months=("orders", "size"), orders=("orders", "sum"), item_value=("item_value", "sum")
        )
        .rename_axis("year")
        .reset_index()
    )


def by_status(data: Dataset) -> pd.DataFrame:
    """``kpi_by_order_status``, the most frequent first."""
    return data.kpis["kpi_by_order_status"].sort_values(
        ["orders", "order_status"], ascending=[False, True], ignore_index=True
    )


def order_values(data: Dataset) -> pd.Series:
    """Item value of every order with items."""
    return data.orders.loc[data.orders["items"] > 0, "item_value"]


def basket_sizes(data: Dataset) -> pd.DataFrame:
    """Orders by number of items; 5 stands for 5 and more."""
    items = data.orders.loc[data.orders["items"] > 0, "items"].clip(upper=5).astype(int)
    counts = items.value_counts().sort_index()
    return pd.DataFrame(
        {
            "items": [f"{n}+" if n == 5 else str(n) for n in counts.index],
            "orders": counts.to_numpy(),
            "share": (counts / counts.sum()).to_numpy(),
        }
    )


def purchase_times(data: Dataset) -> pd.DataFrame:
    """Orders by weekday (rows) and time of day (columns)."""
    moment = data.orders["purchase_ts"].dropna()
    table = pd.crosstab(moment.dt.day_of_week, moment.dt.hour // 4)
    table = table.reindex(index=range(7), columns=range(6), fill_value=0)
    return table.set_axis(WEEKDAYS, axis=0).set_axis(HOUR_BLOCKS, axis=1)
