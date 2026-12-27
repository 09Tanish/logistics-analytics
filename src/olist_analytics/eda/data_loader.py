"""Read what the analysis needs from the warehouse, with the read-only account.

Definitions come from the database: ``order_measures`` says what is delivered, late and
how long it took, and the ``kpi_*`` views hold the finished KPIs. Only the columns that
the analysis uses are read, and no free text.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sqlalchemy import Connection, text

from olist_analytics.config import DatabaseSettings
from olist_analytics.db import quote_identifier, render_sql
from olist_analytics.eda.data_quality import (
    Relation,
    TableProfile,
    check_relations,
    profile_table,
)
from olist_analytics.warehouse import KPI_VIEWS, WAREHOUSE_TABLES

ORDERS_SQL = """
SELECT m.order_key, c.customer_unique_id, m.purchase_date, f.purchase_ts, m.calendar_month,
       m.customer_state, m.order_status, f.is_delivered, f.is_late, m.delivery_days,
       m.delivery_vs_estimate_days, m.delivery_result_order, m.delivery_result,
       f.estimated_delivery_date, m.approval_seconds, m.handling_seconds, m.transit_seconds,
       f.item_count AS items, f.seller_count AS sellers, m.item_value, m.freight_value,
       f.payment_total AS payment_value, m.reviews, m.review_score_total,
       c.latitude, c.longitude
FROM {{warehouse}}.order_measures AS m
JOIN {{warehouse}}.fact_orders AS f ON f.order_key = m.order_key
JOIN {{warehouse}}.dim_customer AS c ON c.customer_key = f.customer_key
ORDER BY f.order_id
"""
ITEMS_SQL = """
SELECT i.order_key, i.order_item_id, i.product_key, s.seller_id,
       COALESCE(s.state, 'unknown') AS seller_state, p.category_name_english AS category,
       i.price, i.freight_value, p.weight_g, p.volume_cm3,
       s.latitude AS seller_latitude, s.longitude AS seller_longitude
FROM {{warehouse}}.fact_order_items AS i
JOIN {{warehouse}}.dim_seller AS s ON s.seller_key = i.seller_key
JOIN {{warehouse}}.dim_product AS p ON p.product_key = i.product_key
ORDER BY i.order_id, i.order_item_id
"""
PAYMENTS_SQL = """
SELECT order_key, payment_sequential, payment_type, payment_installments, payment_value
FROM {{warehouse}}.fact_payments
ORDER BY order_id, payment_sequential
"""

TEXT_COLUMNS = frozenset(
    {
        "customer_unique_id", "calendar_month", "customer_state", "order_status",
        "delivery_result", "seller_id", "seller_state", "category", "payment_type",
    }
)  # fmt: skip
# Repeated values are stored once, which saves most of the memory of 100,000 orders.
CATEGORY_COLUMNS = TEXT_COLUMNS - {"customer_unique_id"}
DATE_COLUMNS = frozenset({"purchase_date", "purchase_ts", "estimated_delivery_date"})
# What happened to its order, copied to each item and payment.
ORDER_COLUMNS = [
    "order_key", "customer_state", "is_delivered", "is_late", "delivery_days",
    "latitude", "longitude",
]  # fmt: skip
EARTH_RADIUS_KM = 6371.0


@dataclass(frozen=True, slots=True)
class Dataset:
    """Everything that the analysis works on."""

    is_synthetic: bool
    orders: pd.DataFrame
    items: pd.DataFrame
    payments: pd.DataFrame
    kpis: dict[str, pd.DataFrame]
    tables: tuple[TableProfile, ...] = field(default=())
    relations: tuple[Relation, ...] = field(default=())


def load_dataset(conn: Connection, db: DatabaseSettings, *, is_synthetic: bool) -> Dataset:
    """Read the warehouse through ``conn``."""
    orders, items, payments = (
        pd.read_sql(text(render_sql(query, db)), conn)
        for query in (ORDERS_SQL, ITEMS_SQL, PAYMENTS_SQL)
    )
    return make_dataset(
        orders,
        items,
        payments,
        {view: _read(conn, db, view) for view in KPI_VIEWS},
        is_synthetic=is_synthetic,
        tables=tuple(profile_table(name, frame) for name, frame in _tables(conn, db)),
        relations=check_relations(conn, db),
    )


def make_dataset(
    orders: pd.DataFrame,
    items: pd.DataFrame,
    payments: pd.DataFrame,
    kpis: dict[str, pd.DataFrame],
    *,
    is_synthetic: bool,
    tables: tuple[TableProfile, ...] = (),
    relations: tuple[Relation, ...] = (),
) -> Dataset:
    """Give every column its type and add the columns that need no definition of their own."""
    orders, items, payments = (set_types(frame) for frame in (orders, items, payments))
    orders["promised_days"] = (orders["estimated_delivery_date"] - orders["purchase_date"]).dt.days
    orders["review_score"] = orders["review_score_total"] / orders["reviews"].where(
        orders["reviews"] > 0
    )
    items = items.merge(orders[ORDER_COLUMNS], on="order_key", how="left", validate="many_to_one")
    items["distance_km"] = distance_km(
        items["seller_latitude"], items["seller_longitude"], items["latitude"], items["longitude"]
    )
    payments = payments.merge(
        orders[["order_key", "is_delivered"]], on="order_key", how="left", validate="many_to_one"
    )
    return Dataset(
        is_synthetic,
        orders,
        items,
        payments,
        {view: set_types(frame) for view, frame in kpis.items()},
        tables,
        relations,
    )


def set_types(frame: pd.DataFrame) -> pd.DataFrame:
    """Copy with numbers as numbers and dates as dates. What is neither becomes missing."""
    typed = {}
    for name in frame.columns:
        column = frame[name]
        if name in CATEGORY_COLUMNS:
            typed[name] = column.astype("category")
        elif name in TEXT_COLUMNS:
            typed[name] = column
        elif name in DATE_COLUMNS or name.endswith("_order_date"):
            typed[name] = pd.to_datetime(column, errors="coerce")
        else:
            numbers = pd.to_numeric(column, errors="coerce")
            typed[name] = numbers.replace([np.inf, -np.inf], np.nan)
    return pd.DataFrame(typed, index=frame.index)


def distance_km(
    lat_1: pd.Series, lon_1: pd.Series, lat_2: pd.Series, lon_2: pd.Series
) -> pd.Series:
    """Great-circle distance; missing if a coordinate is missing."""
    a, b, c, d = (np.radians(series.astype(float)) for series in (lat_1, lon_1, lat_2, lon_2))
    half = np.sin((c - a) / 2) ** 2 + np.cos(a) * np.cos(c) * np.sin((d - b) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(half.clip(0, 1)))


def _read(conn: Connection, db: DatabaseSettings, name: str) -> pd.DataFrame:
    target = f"{quote_identifier(db.warehouse_schema)}.{quote_identifier(name)}"
    return pd.read_sql(text(f"SELECT * FROM {target}"), conn)  # noqa: S608


def _tables(conn: Connection, db: DatabaseSettings) -> Iterator[tuple[str, pd.DataFrame]]:
    """One table at a time, so that only one is in memory."""
    for name in WAREHOUSE_TABLES:
        yield name, _read(conn, db, name)
