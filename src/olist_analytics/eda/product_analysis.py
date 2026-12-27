"""Product categories, prices and payments."""

from __future__ import annotations

import pandas as pd

from olist_analytics.eda.data_loader import Dataset


def by_category(data: Dataset) -> pd.DataFrame:
    """``kpi_by_category`` with prices and the share of the item value, largest first."""
    prices = data.items.groupby("category", observed=True)["price"]
    kpis = data.kpis["kpi_by_category"].sort_values(
        ["item_value", "category"], ascending=[False, True], ignore_index=True
    )
    names = kpis["category"].astype(str)
    total = kpis["item_value"].sum()
    share = kpis["item_value"] / total if total > 0 else kpis["item_value"] * float("nan")
    return kpis.assign(
        avg_price=names.map(prices.mean().to_dict()).astype(float),
        median_price=names.map(prices.median().to_dict()).astype(float),
        value_share=share,
        cumulated_share=share.cumsum(),
    )


def by_payment_type(data: Dataset) -> pd.DataFrame:
    """``kpi_by_payment_type``, the largest value first."""
    return data.kpis["kpi_by_payment_type"].sort_values(
        ["payment_value", "payment_type"], ascending=[False, True], ignore_index=True
    )


def card_payments(data: Dataset) -> pd.DataFrame:
    """Credit-card payments with at least one installment. Only cards allow several."""
    payments = data.payments
    return payments[
        (payments["payment_type"] == "credit_card") & (payments["payment_installments"] >= 1)
    ]


def by_installments(data: Dataset) -> pd.DataFrame:
    """Credit-card payments by number of installments; 12 stands for 12 and more."""
    cards = card_payments(data)
    count = cards["payment_installments"].clip(upper=12).astype(int)
    found = cards.groupby(count)["payment_value"].agg(["size", "median"])
    return pd.DataFrame(
        {
            "installments": [f"{n}+" if n == 12 else str(n) for n in found.index],
            "payments": found["size"].to_numpy(),
            "share": (found["size"] / max(len(cards), 1)).to_numpy(),
            "median_value": found["median"].to_numpy(),
        }
    )


def value_by_payment_type(data: Dataset) -> pd.DataFrame:
    """Order value by the ways to pay that an order uses."""
    orders = data.orders.loc[data.orders["payment_value"] > 0, ["order_key", "payment_value"]]
    kinds = data.payments[data.payments["payment_value"] > 0].astype({"payment_type": str})
    used = kinds.groupby("order_key")["payment_type"].agg(lambda x: " + ".join(sorted(set(x))))
    joined = orders.assign(paid_with=orders["order_key"].map(used.to_dict())).dropna()
    found = joined.groupby("paid_with")["payment_value"].agg(["size", "median", "mean"])
    return (
        found.set_axis(["orders", "median_value", "mean_value"], axis=1)
        .reset_index()
        .sort_values(["orders", "paid_with"], ascending=[False, True], ignore_index=True)
    )
