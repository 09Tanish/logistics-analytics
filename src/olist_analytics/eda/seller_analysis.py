"""Sellers by volume and punctuality."""

from __future__ import annotations

import pandas as pd
from scipy import stats

from olist_analytics.eda.data_loader import Dataset
from olist_analytics.eda.delivery_analysis import with_interval
from olist_analytics.eda.statistical_analysis import ALPHA

NOT_RATED = "too few deliveries to rate"
BELOW, USUAL, ABOVE = "less punctual", "as expected", "more punctual"


def by_seller(data: Dataset, min_deliveries: int) -> pd.DataFrame:
    """``kpi_by_seller`` with an interval and a rating, most orders first.

    A seller is rated only from ``min_deliveries`` on. The rating asks: could this many
    late orders happen by chance if the seller were like all rated sellers together?
    Holm's correction accounts for the number of sellers, so that a long list does not
    produce "bad sellers" by chance.
    """
    sellers = with_interval(
        data.kpis["kpi_by_seller"].sort_values(
            ["orders", "seller_id"], ascending=[False, True], ignore_index=True
        )
    )
    rated = sellers[sellers["delivered_orders"] >= min_deliveries]
    sellers["rating"] = NOT_RATED
    if rated.empty:
        return sellers
    expected = float(rated["late_orders"].sum() / rated["delivered_orders"].sum())
    p_values = pd.Series(
        [
            stats.binomtest(int(late), int(delivered), expected).pvalue
            for late, delivered in zip(rated["late_orders"], rated["delivered_orders"], strict=True)
        ],
        index=rated.index,
        dtype=float,
    ).sort_values(kind="stable")
    steps = pd.Series(range(len(p_values), 0, -1), index=p_values.index)
    different = (p_values * steps).cummax() < ALPHA
    late_share = rated["late_orders"] / rated["delivered_orders"]
    sellers.loc[rated.index, "rating"] = USUAL
    sellers.loc[different.index[different & (late_share[different.index] > expected)], "rating"] = (
        BELOW
    )
    sellers.loc[different.index[different & (late_share[different.index] < expected)], "rating"] = (
        ABOVE
    )
    return sellers


def segments(sellers: pd.DataFrame) -> pd.DataFrame:
    """Sellers, orders and late orders per rating."""
    order = [BELOW, USUAL, ABOVE, NOT_RATED]
    found = sellers.groupby("rating").agg(
        sellers=("seller_id", "size"),
        orders=("orders", "sum"),
        delivered_orders=("delivered_orders", "sum"),
        late_orders=("late_orders", "sum"),
        item_value=("item_value", "sum"),
    )
    return found.reindex([name for name in order if name in found.index]).reset_index()
