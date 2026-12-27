"""The charts of the report: PNG files, and one interactive HTML file.

Colours mean the same everywhere and on the dashboard: blue for orders and deliveries,
orange for late ones. Every chart carries the label of its data, in the picture and in the
file, so that a chart of synthetic data cannot pass for a finding.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import matplotlib as mpl
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.axes import Axes
from matplotlib.colors import LinearSegmentedColormap, LogNorm
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator, PercentFormatter

from olist_analytics.eda import (
    customer_analysis,
    delivery_analysis,
    order_analysis,
    product_analysis,
    seller_analysis,
)
from olist_analytics.eda.insights_generator import Evidence, order_distances
from olist_analytics.eda.statistical_analysis import correlation_matrix
from olist_analytics.eda.text import plural
from olist_analytics.quality import dataset_label

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
STAGES = ("#84b9f3", "#338ced", "#1757ac")
INK, INK_2, GRID, AXIS, NEUTRAL = "#191919", "#666666", "#e7e7e7", "#c2c2c2", "#efefef"
BLUES = LinearSegmentedColormap.from_list("blues", ["#ffffff", "#84b9f3", "#257de0", "#0e3d7e"])
# For marks on white: the lowest value must stay visible.
MARK_BLUES = LinearSegmentedColormap.from_list("mark blues", ["#b6d5f8", "#338ced", "#0e3d7e"])
DIVERGING = LinearSegmentedColormap.from_list("diverging", ["#ec4647", NEUTRAL, BLUE])
DPI = 150
STYLE: dict[str, Any] = {
    "font.family": "DejaVu Sans",  # comes with Matplotlib, so every computer has it
    "font.size": 9,
    "text.color": INK,
    "axes.edgecolor": AXIS,
    "axes.labelcolor": INK_2,
    "axes.titlesize": 10,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.grid": True,
    "axes.axisbelow": True,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "grid.color": GRID,
    "grid.linewidth": 0.8,
    "xtick.color": INK_2,
    "ytick.color": INK_2,
    "xtick.labelcolor": INK_2,
    "ytick.labelcolor": INK_2,
    "legend.frameon": False,
    "lines.linewidth": 2,
    "patch.linewidth": 0,
}
# In every chart file. The repository guard looks for it (see repo_guard.py).
CHART_MARK = "Olist EDA chart"


@dataclass(frozen=True, slots=True)
class Chart:
    """A chart and what it shows, in words."""

    name: str
    title: str
    draw: Callable[[Evidence, Figure], None]
    height: float = 3.6
    width: float = 8


def _thousands(axis: Any) -> None:
    if axis.get_scale() == "linear":
        axis.set_major_locator(MaxNLocator(nbins=7, integer=True))
    axis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:,.0f}"))


def _empty(ax: Axes, message: str) -> None:
    ax.set_axis_off()
    ax.text(0.5, 0.5, message, ha="center", va="center", color=INK_2, transform=ax.transAxes)


def _months(ax: Axes, months: pd.Series) -> None:
    step = max(1, round(len(months) / 10))
    ax.set_xticks(range(0, len(months), step), months.astype(str).iloc[::step])
    ax.grid(visible=False, axis="x")


def _bars(ax: Axes, names: pd.Series, values: pd.Series, labels: list[str], color: Any) -> None:
    """Horizontal bars with their value at the end, the first on top."""
    ax.barh(range(len(names)), values, color=color, height=0.7)
    ax.set_yticks(range(len(names)), [str(name).replace("_", " ") for name in names])
    ax.invert_yaxis()
    ax.grid(visible=False, axis="y")
    for i, (value, label) in enumerate(zip(values, labels, strict=True)):
        ax.text(value, i, f" {label}", va="center", color=INK, fontsize=8)
    ax.margins(x=0.2)


# ---------------------------------------------------------------- orders and sales
def _orders_by_month(e: Evidence, figure: Figure) -> None:
    months = order_analysis.by_month(e.data)
    count, value = figure.subplots(2, 1, sharex=True)
    colors = np.where(months["full"], BLUE, AXIS)
    count.bar(range(len(months)), months["orders"], color=colors, width=0.8)
    count.set_title("Orders (grey: months too incomplete for a trend)")
    value.plot(months["item_value"], color=BLUE, marker="o", markersize=4)
    value.set_ylim(bottom=0)
    value.set_title("Item value in R$")
    for ax in (count, value):
        _thousands(ax.yaxis)
        _months(ax, months["calendar_month"])
    value.set_xlabel("Month of purchase")


def _status(e: Evidence, figure: Figure) -> None:
    statuses = order_analysis.by_status(e.data)
    ax = figure.subplots()
    labels = [
        f"{n:,} ({share:.1f}%)"
        for n, share in zip(statuses["orders"], statuses["orders_pct"], strict=True)
    ]
    _bars(ax, statuses["order_status"], statuses["orders"], labels, BLUE)
    ax.set_xlabel("Orders")
    _thousands(ax.xaxis)


def _order_values(e: Evidence, figure: Figure) -> None:
    values = order_analysis.order_values(e.data)
    values = values[values > 0]
    ax = figure.subplots()
    if values.nunique() < 2:
        return _empty(ax, "Too few orders with items")
    sns.histplot(x=values, bins=30, log_scale=True, color=BLUE, edgecolor="white", alpha=1, ax=ax)
    median = values.median()
    ax.axvline(median, color=INK, linewidth=1.2, linestyle="--")
    ax.text(median, ax.get_ylim()[1], f" median R$ {median:,.2f}", va="top", color=INK)
    ax.set(xlabel="Item value per order in R$ (logarithmic scale)", ylabel="Orders")
    _thousands(ax.xaxis)
    _thousands(ax.yaxis)
    return None


def _purchase_times(e: Evidence, figure: Figure) -> None:
    ax = figure.subplots()
    table = order_analysis.purchase_times(e.data)
    sns.heatmap(
        table, cmap=BLUES, vmin=0, annot=True, fmt=",d", linewidths=2, ax=ax,
        cbar_kws={"label": "Orders"},
    )  # fmt: skip
    ax.set(xlabel="Hour of purchase", ylabel="")
    ax.tick_params(length=0, rotation=0)


# ---------------------------------------------------------------- delivery
def _delivery_by_month(e: Evidence, figure: Figure) -> None:
    months = delivery_analysis.with_interval(order_analysis.by_month(e.data))
    share, time = figure.subplots(2, 1, sharex=True)
    x = np.arange(len(months))
    share.fill_between(
        x, months["on_time_low"], months["on_time_high"], color=BLUE, alpha=0.15, linewidth=0,
        label="95% interval",
    )  # fmt: skip
    share.plot(x, months["on_time_pct"], color=BLUE, marker="o", markersize=4, label="On time")
    share.set_ylim(0, 105)
    share.yaxis.set_major_formatter(PercentFormatter(decimals=0))
    share.set_title("Delivered orders that arrived on time")
    share.legend(loc="lower left", ncols=2)
    time.plot(x, months["avg_delivery_days"], color=BLUE, marker="o", markersize=4)
    time.set_ylim(bottom=0)
    time.set_title("Average delivery time in days")
    for ax in (share, time):
        _months(ax, months["calendar_month"])
    time.set_xlabel("Month of purchase")


def _delivery_days(e: Evidence, figure: Figure) -> None:
    values = delivery_analysis.delivered_orders(e.data)["delivery_days"].dropna()
    ax = figure.subplots()
    if values.empty:
        return _empty(ax, "No delivered orders")
    limit = values.quantile(0.99)
    sns.histplot(x=values[values <= limit], bins=30, color=BLUE, edgecolor="white", alpha=1, ax=ax)
    for quantile, label in ((0.5, "median"), (0.95, "95th percentile")):
        value = values.quantile(quantile)
        ax.axvline(value, color=INK, linewidth=1.2, linestyle="--")
        ax.text(value, ax.get_ylim()[1], f" {label}\n {value:.1f}", va="top", color=INK)
    ax.set(xlabel="Days from purchase to delivery (slowest 1% not shown)", ylabel="Orders")
    _thousands(ax.yaxis)
    return None


def _delay(e: Evidence, figure: Figure) -> None:
    margin = delivery_analysis.promise_accuracy(e.data)["days_vs_promise"].dropna()
    ax = figure.subplots()
    if margin.empty:
        return _empty(ax, "No delivered orders")
    low, high = margin.quantile([0.005, 0.995])
    counts = margin.astype(int).value_counts().sort_index()
    counts = counts[(counts.index >= low) & (counts.index <= high)]
    for flag, color, label in ((False, BLUE, "On time"), (True, ORANGE, "Late")):
        part = counts[(counts.index > 0) == flag]
        ax.bar(part.index, part, color=color, width=0.85, label=label)
    ax.axvline(0.5, color=INK, linewidth=1.2)
    ax.set(xlabel="Days after the promised date (extreme 1% not shown)", ylabel="Orders")
    ax.legend()
    _thousands(ax.yaxis)
    return None


def _promise(e: Evidence, figure: Figure) -> None:
    accuracy = delivery_analysis.promise_accuracy(e.data).dropna()
    ax = figure.subplots()
    if accuracy.empty:
        return _empty(ax, "No delivered orders")
    many = len(accuracy) > 3000
    limit = float(accuracy[["promised_days", "actual_days"]].quantile(0.99).max())
    if many:
        shown = accuracy[(accuracy[["promised_days", "actual_days"]] <= limit).all(axis=1)]
        # Both are whole days: cells of whole days, or some would hold no day and stay empty.
        step = int(np.ceil((limit + 1) / 60))
        edges = np.arange(0, limit + 1 + step, step) - 0.5
        *_, cells = ax.hist2d(
            shown["promised_days"], shown["actual_days"], bins=[edges, edges], cmap=MARK_BLUES,
            cmin=1, norm=LogNorm(),
        )  # fmt: skip
        figure.colorbar(cells, ax=ax, label="Orders (logarithmic scale)")
    else:
        for flag, color, label in ((0, BLUE, "On time"), (1, ORANGE, "Late")):
            part = accuracy[accuracy["is_late"] == flag]
            ax.scatter(
                part["promised_days"], part["actual_days"], s=18, color=color, alpha=0.7,
                linewidth=0, label=label,
            )  # fmt: skip
        ax.legend(loc="upper right", bbox_to_anchor=(1, 1.12), ncols=2)
    ax.plot([0, limit], [0, limit], color=INK, linewidth=1.2, linestyle="--")
    ax.text(limit, limit, "on the promised day ", ha="right", va="bottom", color=INK, fontsize=8)
    ax.set(xlabel="Promised days", ylabel="Actual days", xlim=(0, None), ylim=(0, None))
    return None


def _on_time_by_state(e: Evidence, figure: Figure) -> None:
    states = delivery_analysis.by_state(e.data)
    states = states[states["delivered_orders"] > 0].sort_values(
        ["on_time_pct", "customer_state"], ascending=[False, True]
    )
    ax = figure.subplots()
    y = np.arange(len(states))
    enough = states["delivered_orders"] >= e.min_deliveries
    ax.hlines(y, states["on_time_low"], states["on_time_high"], color=AXIS, linewidth=2)
    ax.scatter(states["on_time_pct"], y, color=np.where(enough, BLUE, AXIS), s=36, zorder=3)
    average = float(e.data.kpis["kpi_overview"]["on_time_pct"].iloc[0])
    ax.axvline(average, color=INK, linewidth=1.2, linestyle="--")
    ax.set_title(f"Dashed: all orders, {average:.1f}%. Lines: 95% interval")
    names = [
        f"{state} ({n:,})"
        for state, n in zip(states["customer_state"], states["delivered_orders"], strict=True)
    ]
    ax.set_yticks(y, names)
    ax.invert_yaxis()
    ax.grid(visible=False, axis="y")
    ax.xaxis.set_major_locator(MaxNLocator(nbins=7, steps=[1, 2, 5, 10], min_n_ticks=3))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:g}%"))
    ax.set(xlabel="On time", ylabel="Customer state (deliveries)")


def _stages(e: Evidence, figure: Figure) -> None:
    stages = delivery_analysis.stages_by_month(e.data)
    ax = figure.subplots()
    bottom = np.zeros(len(stages))
    for column, label, color in zip(
        ("avg_approval_days", "avg_handling_days", "avg_transit_days"),
        ("Approval", "Handling by the seller", "Transit"),
        STAGES,
        strict=True,
    ):
        values = stages[column].fillna(0).to_numpy(dtype=float)
        ax.bar(
            range(len(stages)), values, bottom=bottom, color=color, label=label, width=0.8,
            edgecolor="white", linewidth=1,
        )  # fmt: skip
        bottom += values
    _months(ax, stages["calendar_month"])
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1), ncols=3)
    ax.set(xlabel="Month of purchase", ylabel="Average days")


def _freight(e: Evidence, figure: Figure) -> None:
    orders = delivery_analysis.delivered_orders(e.data)
    orders = orders[orders["items"] > 0]
    if orders.empty:
        return _empty(figure.subplots(), "No delivered orders with items")
    left, right = figure.subplots(1, 2)
    label = orders["is_late"].map({0: "On time", 1: "Late"})
    sns.boxplot(
        x=label, y=orders["freight_value"], order=["On time", "Late"], hue=label, ax=left,
        hue_order=["On time", "Late"], palette=[BLUE, ORANGE], width=0.5, showfliers=False,
        legend=False, linewidth=1.2, linecolor=INK,
    )  # fmt: skip
    left.set(xlabel="", ylabel="Freight per order in R$")
    left.set_title("Freight (without outliers)")
    bands = delivery_analysis.by_freight(e.data)
    if bands.empty:
        return _empty(right, "Too few different freight values")
    right.bar(range(len(bands)), bands["late_pct"], color=ORANGE, width=0.7)
    for i, value in enumerate(bands["late_pct"]):
        right.text(i, value, f"{value:.1f}%", ha="center", va="bottom", fontsize=8)
    right.set_xticks(range(len(bands)), [f"{value:,.2f}" for value in bands["median_freight"]])
    right.set(xlabel="Median freight of five equal groups in R$", ylabel="")
    right.yaxis.set_major_formatter(PercentFormatter(decimals=0))
    right.set_title("Late orders by freight")
    right.grid(visible=False, axis="x")
    return None


def _reviews(e: Evidence, figure: Figure) -> None:
    results = delivery_analysis.by_result(e.data)
    ax = figure.subplots()
    colors = [ORANGE if "late" in str(name) else BLUE for name in results["delivery_result"]]
    colors = [
        AXIS if name == "not delivered" else color
        for name, color in zip(results["delivery_result"], colors, strict=True)
    ]
    labels = [
        f"{score:.2f} ({plural(n, 'review')})" if n else "no reviews"
        for score, n in zip(results["avg_review_score"], results["reviews"], strict=True)
    ]
    _bars(ax, results["delivery_result"], results["avg_review_score"].fillna(0), labels, colors)
    ax.set(xlabel="Average review score (1 to 5)", xlim=(0, 6.2))
    ax.set_xticks(range(6))


# ---------------------------------------------------------------- customers and sellers
def _map(e: Evidence, figure: Figure) -> None:
    states = customer_analysis.state_locations(e.data)
    ax = figure.subplots()
    if states.empty:
        return _empty(ax, "No known locations")
    sizes = 60 + 900 * states["orders"] / states["orders"].max()
    dots = ax.scatter(
        states["longitude"], states["latitude"], s=sizes, c=states["on_time_pct"], cmap=MARK_BLUES,
        edgecolor="white", linewidth=1.5, alpha=0.95,
        vmin=min(50.0, float(states["on_time_pct"].min())), vmax=100,
    )  # fmt: skip
    for row, size in zip(states.itertuples(), sizes, strict=True):
        below = -np.sqrt(size) / 2 - 1  # the size of a mark is its area
        ax.annotate(
            str(row.customer_state), (row.longitude, row.latitude), xytext=(0, below),
            textcoords="offset points", ha="center", va="top", fontsize=8, fontweight="bold",
        )  # fmt: skip
    bar = figure.colorbar(dots, ax=ax, label="On time")
    bar.ax.yaxis.set_major_formatter(PercentFormatter(decimals=0))
    ax.set_aspect("equal")
    ax.margins(0.12)
    ax.set(xlabel="Longitude", ylabel="Latitude")
    ax.set_title("Size: orders")


def _orders_by_state(e: Evidence, figure: Figure) -> None:
    states = delivery_analysis.by_state(e.data).head(15)
    ax = figure.subplots()
    total = e.data.kpis["kpi_overview"]["orders"].iloc[0]
    labels = [f"{n:,} ({100 * n / total:.1f}%)" for n in states["orders"]]
    _bars(ax, states["customer_state"], states["orders"], labels, BLUE)
    ax.set_xlabel("Orders")
    _thousands(ax.xaxis)


def _concentration(e: Evidence, figure: Figure) -> None:
    ax = figure.subplots()
    people = customer_analysis.customers(e.data)["item_value"]
    for values, label, color in (
        (e.sellers["item_value"], "Sellers", BLUE),
        (people[people > 0], "Customers", AQUA),
    ):
        ordered = np.sort(values.to_numpy(dtype=float))[::-1]
        if not ordered.sum() > 0:
            continue
        share = np.insert(np.cumsum(ordered) / ordered.sum(), 0, 0)
        ax.plot(100 * np.linspace(0, 1, len(share)), 100 * share, color=color, label=label)
    ax.plot([0, 100], [0, 100], color=AXIS, linewidth=1.2, linestyle="--", label="All equal")
    ax.legend(loc="lower right")
    ax.xaxis.set_major_formatter(PercentFormatter(decimals=0))
    ax.yaxis.set_major_formatter(PercentFormatter(decimals=0))
    ax.set(xlabel="Largest sellers or customers first", ylabel="Share of the item value")


def _sellers(e: Evidence, figure: Figure) -> None:
    ax = figure.subplots()
    sellers = e.sellers[e.sellers["delivered_orders"] > 0]
    if sellers.empty:
        return _empty(ax, "No delivered orders")
    colors = {
        seller_analysis.BELOW: ORANGE,
        seller_analysis.USUAL: BLUE,
        seller_analysis.ABOVE: AQUA,
        seller_analysis.NOT_RATED: AXIS,
    }
    for rating, color in reversed(colors.items()):
        part = sellers[sellers["rating"] == rating]
        if len(part):
            ax.scatter(
                part["delivered_orders"], part["on_time_pct"], s=30, color=color, alpha=0.8,
                edgecolor="white", linewidth=0.8, label=f"{rating} ({len(part):,})",
            )  # fmt: skip
    if sellers["delivered_orders"].max() > 200:
        ax.set_xscale("log")
        _thousands(ax.xaxis)
    else:
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.yaxis.set_major_formatter(PercentFormatter(decimals=0))
    ax.set(xlabel="Delivered orders per seller", ylabel="On time", ylim=(-3, 105))
    ax.legend(loc="lower right")
    return None


# ---------------------------------------------------------------- products and payments
def _categories(e: Evidence, figure: Figure) -> None:
    categories = product_analysis.by_category(e.data).head(12)
    ax = figure.subplots()
    labels = [
        f"{value:,.0f} ({100 * share:.1f}%)"
        for value, share in zip(categories["item_value"], categories["value_share"], strict=True)
    ]
    _bars(ax, categories["category"], categories["item_value"], labels, BLUE)
    ax.set_xlabel("Item value in R$")
    _thousands(ax.xaxis)


def _prices(e: Evidence, figure: Figure) -> None:
    ax = figure.subplots()
    names = product_analysis.by_category(e.data).head(12)["category"].astype(str).tolist()
    items = e.data.items.astype({"category": str})
    items = items[items["category"].isin(names) & (items["price"] > 0)]
    if items.empty:
        return _empty(ax, "No items")
    sns.boxplot(
        x=items["price"], y=items["category"], order=names, color=STAGES[0], width=0.6, ax=ax,
        log_scale=items["price"].skew() >= 1, linewidth=1.2, linecolor=INK, fliersize=2,
    )  # fmt: skip
    ax.set_yticks(range(len(names)), [name.replace("_", " ") for name in names])
    ax.set(xlabel="Item price in R$", ylabel="")
    ax.grid(visible=False, axis="y")
    _thousands(ax.xaxis)
    return None


def _payment_types(e: Evidence, figure: Figure) -> None:
    payments = product_analysis.by_payment_type(e.data)
    ax = figure.subplots()
    labels = [
        f"{share:.1f}% ({plural(n, 'payment')})"
        for share, n in zip(payments["payment_value_pct"], payments["payments"], strict=True)
    ]
    _bars(ax, payments["payment_type"], payments["payment_value"], labels, BLUE)
    ax.set_xlabel("Payment value in R$")
    ax.margins(x=0.3)
    _thousands(ax.xaxis)


def _installments(e: Evidence, figure: Figure) -> None:
    found = product_analysis.by_installments(e.data)
    if found.empty:
        return _empty(figure.subplots(), "No credit-card payments")
    count, value = figure.subplots(1, 2)
    for ax, column, title in (
        (count, "payments", "Credit-card payments"),
        (value, "median_value", "Median payment in R$"),
    ):
        ax.bar(range(len(found)), found[column], color=BLUE, width=0.75)
        ax.set_xticks(range(len(found)), found["installments"])
        ax.set_title(title)
        ax.set_xlabel("Installments")
        ax.grid(visible=False, axis="x")
        _thousands(ax.yaxis)
    return None


# ---------------------------------------------------------------- statistics
def correlation_measures(e: Evidence) -> dict[str, pd.Series]:
    """The order measures of the correlation table."""
    orders = delivery_analysis.delivered_orders(e.data)
    return {
        "Item value": orders["item_value"].where(orders["items"] > 0),
        "Freight": orders["freight_value"].where(orders["items"] > 0),
        "Items": orders["items"].where(orders["items"] > 0),
        "Distance": orders["order_key"].map(order_distances(e.data)),
        "Promised days": orders["promised_days"],
        "Handling time": orders["handling_seconds"],
        "Transit time": orders["transit_seconds"],
        "Delivery time": orders["delivery_days"],
        "Days late": orders["delivery_vs_estimate_days"],
        "Review score": orders["review_score"],
    }


def _correlations(e: Evidence, figure: Figure) -> None:
    ax = figure.subplots()
    matrix = correlation_matrix(correlation_measures(e))
    hidden = np.triu(np.ones(matrix.shape, dtype=bool))
    sns.heatmap(
        matrix.iloc[1:, :-1], mask=hidden[1:, :-1], cmap=DIVERGING, vmin=-1, vmax=1, annot=True,
        fmt=".2f", linewidths=2, ax=ax, cbar_kws={"label": "Spearman's rank correlation"},
        annot_kws={"fontsize": 8},
    )  # fmt: skip
    ax.grid(visible=False)
    ax.tick_params(length=0)
    for label in ax.get_xticklabels():
        label.set(rotation=35, ha="right")


def _outliers(e: Evidence, figure: Figure) -> None:
    orders = delivery_analysis.delivered_orders(e.data)
    groups = {
        "Item value in R$": orders.loc[orders["items"] > 0, "item_value"],
        "Freight in R$": orders.loc[orders["items"] > 0, "freight_value"],
        "Delivery days": orders["delivery_days"],
    }
    for ax, (label, values) in zip(figure.subplots(1, 3), groups.items(), strict=True):
        known = values.dropna()
        if known.empty:
            _empty(ax, "No values")
            continue
        sns.boxplot(
            y=known, ax=ax, color=STAGES[0], width=0.4, linewidth=1.2, linecolor=INK, fliersize=2,
            log_scale=bool(known.min() > 0 and known.skew() >= 1),
        )  # fmt: skip
        ax.set(title=label, ylabel="", xlabel="")
        _thousands(ax.yaxis)


CHARTS: tuple[Chart, ...] = (
    Chart("orders_by_month", "Orders and item value by month", _orders_by_month, 4.8),
    Chart("order_status", "Orders by status", _status, 3.2),
    Chart("order_values", "How much an order is worth", _order_values),
    Chart("purchase_times", "When customers order", _purchase_times, 3.4),
    Chart("delivery_by_month", "Delivery performance by month", _delivery_by_month, 5.0),
    Chart("delivery_days", "How long delivery takes", _delivery_days),
    Chart("delay", "Delivery compared with the promised date", _delay),
    Chart("promise", "Promised and actual delivery time", _promise, 4.6),
    Chart("stages", "Where the delivery time is spent", _stages, 3.8),
    Chart("on_time_by_state", "On-time share by customer state", _on_time_by_state, 5.4),
    Chart("freight", "Freight and punctuality", _freight),
    Chart("reviews", "Review score by delivery result", _reviews, 2.8),
    Chart("map", "Where customers are and how punctual delivery is", _map, 5.6, 6),
    Chart("orders_by_state", "Orders by customer state", _orders_by_state, 4.2),
    Chart("sellers", "Sellers by volume and punctuality", _sellers, 4.4),
    Chart("concentration", "How concentrated sales are", _concentration, 4.2),
    Chart("categories", "Item value by product category", _categories, 4.2),
    Chart("prices", "Item prices by product category", _prices, 4.4),
    Chart("payment_types", "Payment value by type", _payment_types, 2.6),
    Chart("installments", "Credit-card installments", _installments),
    Chart("correlations", "Which order measures move together", _correlations, 5.4),
    Chart("outliers", "Spread and outliers of order measures", _outliers, 3.8),
)


def save_charts(evidence: Evidence, folder: Path) -> list[Path]:
    """Draw every chart into ``folder``."""
    folder.mkdir(parents=True, exist_ok=True)
    label = dataset_label(evidence.data.is_synthetic)
    paths = []
    with mpl.rc_context(cast(Any, STYLE)):
        for chart in CHARTS:
            figure = Figure(figsize=(chart.width, chart.height + 0.6), layout="constrained")
            chart.draw(evidence, figure)
            figure.suptitle(
                chart.title, x=0.01, ha="left", fontsize=13, fontweight="bold", color=INK
            )
            figure.supxlabel(f"Data: {label}", x=0.01, ha="left", fontsize=8, color=INK_2)
            path = folder / f"{chart.name}.png"
            figure.savefig(
                path,
                dpi=DPI,
                facecolor="white",
                metadata={
                    "Title": chart.title,
                    "Description": f"{CHART_MARK}. Dataset: {label}",
                    "Software": None,
                },
            )
            paths.append(path)
    return paths


# ---------------------------------------------------------------- interactive
def write_interactive(evidence: Evidence, path: Path) -> None:
    """One HTML file with the charts where pointing at a mark helps. It needs no internet."""
    import plotly.express as px
    import plotly.io as pio

    months = order_analysis.by_month(evidence.data)
    states = customer_analysis.state_locations(evidence.data)
    sellers = evidence.sellers[evidence.sellers["delivered_orders"] > 0]
    categories = product_analysis.by_category(evidence.data)
    hover = {"orders": ":,", "on_time_pct": ":.1f", "avg_delivery_days": ":.1f"}
    names = {
        "calendar_month": "Month of purchase", "orders": "Orders", "on_time_pct": "On time (%)",
        "avg_delivery_days": "Delivery days", "item_value": "Item value (R$)",
        "delivered_orders": "Delivered orders", "late_orders": "Late orders",
        "seller_id": "Seller", "rating": "Punctuality", "category": "Category",
        "freight_pct": "Freight (% of item value)", "customer_state": "State",
        "longitude": "Longitude", "latitude": "Latitude", "items": "Items",
    }  # fmt: skip
    ratings = {
        seller_analysis.BELOW: ORANGE, seller_analysis.USUAL: BLUE,
        seller_analysis.ABOVE: AQUA, seller_analysis.NOT_RATED: AXIS,
    }  # fmt: skip
    figures = [
        px.bar(
            months, x="calendar_month", y="orders", title="Orders by month", labels=names,
            hover_data={**hover, "item_value": ":,.0f"}, color_discrete_sequence=[BLUE],
        ),
        px.line(
            months, x="calendar_month", y="on_time_pct", title="On-time share by month",
            labels=names, markers=True, hover_data={**hover, "late_orders": ":,"},
            color_discrete_sequence=[BLUE], range_y=[0, 105],
        ),
        px.scatter(
            states, x="longitude", y="latitude", size="orders", color="on_time_pct",
            text="customer_state", title="Customer states: orders (size) and on-time share",
            labels=names, hover_data=hover, size_max=20,
            color_continuous_scale=["#cce3fd", "#338ced", "#0e3d7e"],
        )
        .update_traces(textposition="bottom center", marker_opacity=0.95)
        .update_yaxes(scaleanchor="x", constrain="domain")
        .update_xaxes(constrain="domain")
        .update_layout(height=680),
        px.scatter(
            sellers, x="delivered_orders", y="on_time_pct", color="rating",
            title="Sellers by volume and punctuality", labels=names, color_discrete_map=ratings,
            hover_data={"seller_id": True, "late_orders": ":,", "item_value": ":,.0f"},
            log_x=bool(sellers["delivered_orders"].max() > 200),
        ),
        px.scatter(
            categories, x="item_value", y="freight_pct", size="items",
            title="Product categories: item value and freight", labels=names,
            hover_name="category", color_discrete_sequence=[BLUE], size_max=40,
        ),
    ]  # fmt: skip
    label = dataset_label(evidence.data.is_synthetic)
    parts = [
        pio.to_html(
            figure.update_layout(
                template="plotly_white", height=figure.layout.height or 460, font_color=INK
            ),
            full_html=False,
            include_plotlyjs=i == 0,  # the library itself, once: no download when opened
            div_id=f"chart-{i + 1}",
            config={"displaylogo": False, "responsive": True},
        )
        for i, figure in enumerate(figures)
    ]
    path.write_text(
        "<!DOCTYPE html>\n"
        f'<html lang="en"><head><meta charset="utf-8"><!-- {CHART_MARK}. Dataset: {label} -->\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>Interactive charts</title><style>body{font-family:system-ui,sans-serif;"
        "max-width:1100px;margin:0 auto;padding:16px;color:#191919}"
        "p{background:#fbb315;padding:8px 12px}</style></head>\n"
        f"<body><h1>Interactive charts</h1><p>Data: {html.escape(label)}</p>\n"
        + "\n".join(re.sub(r"[ \t]+$", "", part, flags=re.MULTILINE) for part in parts)
        + "\n</body></html>\n",
        encoding="utf-8",
        newline="\n",
    )
