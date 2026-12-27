"""Where customers are, how much they buy and whether they come back.

A customer is a person (``customer_unique_id``). The source gives every order its own
``customer_id``, which would hide repeat purchases.
"""

from __future__ import annotations

import pandas as pd

from olist_analytics.eda.data_loader import Dataset

HIGH_VALUE_QUANTILE = 0.75


def customers(data: Dataset) -> pd.DataFrame:
    """One row per person: orders, item value, first and last purchase."""
    return (
        data.orders.groupby("customer_unique_id")
        .agg(
            orders=("order_key", "size"),
            item_value=("item_value", "sum"),
            first_purchase=("purchase_ts", "min"),
            last_purchase=("purchase_ts", "max"),
        )
        .reset_index()
    )


def repeat_purchases(data: Dataset) -> dict[str, float]:
    """How many people ordered again, and after how many days."""
    people = customers(data)
    again = people[people["orders"] > 1]
    ordered = data.orders.sort_values(["customer_unique_id", "purchase_ts"], kind="stable")
    gaps = ordered.groupby("customer_unique_id")["purchase_ts"].diff().dropna()
    return {
        "customers": len(people),
        "repeat_customers": len(again),
        "repeat_share": len(again) / len(people) if len(people) else float("nan"),
        "orders_of_repeat_customers": int(again["orders"].sum()),
        "median_days_between": gaps.dt.total_seconds().median() / 86_400,
    }


def segments(data: Dataset) -> pd.DataFrame:
    """Customers by loyalty and spending. The limit for "high" is the top quarter."""
    people = customers(data)
    people = people[people["item_value"] > 0]
    limit = people["item_value"].quantile(HIGH_VALUE_QUANTILE)
    again, high = people["orders"] > 1, people["item_value"] >= limit
    rows = []
    for name, chosen in (
        ("Repeat, high spending", again & high),
        ("Repeat, other", again & ~high),
        ("One order, high spending", ~again & high),
        ("One order, other", ~again & ~high),
    ):
        group = people[chosen]
        rows.append(
            {
                "segment": name,
                "customers": len(group),
                "customer_share": len(group) / len(people) if len(people) else float("nan"),
                "item_value": group["item_value"].sum(),
                "value_share": group["item_value"].sum() / people["item_value"].sum()
                if len(people)
                else float("nan"),
            }
        )
    return pd.DataFrame(rows)


def state_locations(data: Dataset) -> pd.DataFrame:
    """The median position of the customers of each state, with its KPIs, for the map."""
    places = (
        data.orders.dropna(subset=["latitude", "longitude"])
        .groupby("customer_state", observed=True)[["latitude", "longitude"]]
        .median()
        .reset_index()
    )
    kpis = data.kpis["kpi_by_customer_state"]
    return (
        kpis.astype({"customer_state": str})
        .merge(places.astype({"customer_state": str}), on="customer_state")
        .sort_values("orders", ascending=False, kind="stable", ignore_index=True)
    )
