"""Size, types, missing values, duplicates and relations of the warehouse tables.

The source files have their own profile (``olist-pipeline profile``) and 156 checks
(``olist-pipeline quality``). This module looks at what the analysis receives.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import Connection, text

from olist_analytics.config import DatabaseSettings
from olist_analytics.db import render_sql

# Numbers that the warehouse build gives out. They say nothing about a record.
SURROGATE_KEYS = frozenset({"customer_key", "seller_key", "product_key", "order_key"})
MEGABYTE = 1_000_000

# (table, its column, table it points to): the foreign keys of the star schema.
RELATIONS: tuple[tuple[str, str, str], ...] = (
    ("fact_orders", "customer_key", "dim_customer"),
    ("fact_order_items", "order_key", "fact_orders"),
    ("fact_order_items", "product_key", "dim_product"),
    ("fact_order_items", "seller_key", "dim_seller"),
    ("fact_payments", "order_key", "fact_orders"),
    ("fact_reviews", "order_key", "fact_orders"),
)


@dataclass(frozen=True, slots=True)
class ColumnProfile:
    name: str
    dtype: str
    missing: int
    distinct: int


@dataclass(frozen=True, slots=True)
class TableProfile:
    name: str
    rows: int
    memory_mb: float
    duplicate_rows: int
    columns: tuple[ColumnProfile, ...]


@dataclass(frozen=True, slots=True)
class Relation:
    """How the rows of ``child`` point to the rows of ``parent``."""

    child: str
    parent: str
    column: str
    orphans: int
    parents_without_child: int
    max_children: int


def profile_table(name: str, frame: pd.DataFrame) -> TableProfile:
    """Describe one table."""
    return TableProfile(
        name,
        len(frame),
        float(frame.memory_usage(index=False, deep=True).sum()) / MEGABYTE,
        duplicate_rows(frame),
        tuple(
            ColumnProfile(
                str(column),
                str(frame[column].dtype),
                int(frame[column].isna().sum()),
                int(frame[column].nunique()),
            )
            for column in frame.columns
        ),
    )


def duplicate_rows(frame: pd.DataFrame) -> int:
    """Rows that repeat an earlier row in everything but the table's own surrogate key.

    In a dimension the surrogate key is always different and would hide a duplicate. In
    a fact table it names the order, so it counts.
    """
    first = str(frame.columns[0]) if len(frame.columns) else ""
    own_key = first in SURROGATE_KEYS and frame[first].is_unique
    compared = frame.drop(columns=first) if own_key else frame
    return int(compared.duplicated().sum()) if len(compared.columns) else 0


def missing_values(tables: tuple[TableProfile, ...]) -> pd.DataFrame:
    """Every column with missing values, the most affected first."""
    rows = [
        (table.name, column.name, column.missing, column.missing / table.rows)
        for table in tables
        for column in table.columns
        if column.missing
    ]
    found = pd.DataFrame(rows, columns=["table", "column", "missing", "share"])
    return found.sort_values(
        ["share", "table", "column"], ascending=[False, True, True], ignore_index=True
    )


def check_relations(conn: Connection, db: DatabaseSettings) -> tuple[Relation, ...]:
    """Count orphans and children of every relation, in the database."""
    found = []
    for child, column, parent in RELATIONS:
        query = f"""
            SELECT
                (SELECT COUNT(*) FROM {{{{warehouse}}}}.{child} AS c
                 LEFT JOIN {{{{warehouse}}}}.{parent} AS p ON p.{column} = c.{column}
                 WHERE p.{column} IS NULL) AS orphans,
                (SELECT COUNT(*) FROM {{{{warehouse}}}}.{parent} AS p
                 LEFT JOIN (SELECT DISTINCT {column} FROM {{{{warehouse}}}}.{child}) AS c
                 ON c.{column} = p.{column}
                 WHERE c.{column} IS NULL) AS childless,
                (SELECT COALESCE(MAX(n), 0) FROM
                 (SELECT COUNT(*) AS n FROM {{{{warehouse}}}}.{child} GROUP BY {column}) AS g
                ) AS most
        """  # noqa: S608 - names come from RELATIONS
        row = conn.execute(text(render_sql(query, db))).one()
        found.append(
            Relation(child, parent, column, int(row.orphans), int(row.childless), int(row.most))
        )
    return tuple(found)


def unusual_values(
    orders: pd.DataFrame, items: pd.DataFrame, payments: pd.DataFrame
) -> pd.DataFrame:
    """Values that are possible but need care, and what the analysis does with them."""
    delivered = orders["order_status"] == "delivered"
    repeated = items.duplicated(["order_key", "product_key", "seller_id"])
    rows: list[tuple[str, int, int, str]] = [
        (
            "Orders without items",
            int((orders["items"] == 0).sum()),
            len(orders),
            "Left out of order values",
        ),
        (
            "Orders without payment",
            int((orders["payment_value"] <= 0).sum()),
            len(orders),
            "Left out of payment analysis",
        ),
        (
            "Status delivered but no delivery date",
            int((delivered & (orders["is_delivered"] == 0)).sum()),
            int(delivered.sum()),
            "Not counted as delivered, as in the KPI views",
        ),
        (
            "Handed over before the approval was recorded",
            int((orders["handling_seconds"] < 0).sum()),
            int(orders["handling_seconds"].notna().sum()),
            "Kept, as in the KPI views",
        ),
        (
            "Promised date before the purchase",
            int((orders["promised_days"] < 0).sum()),
            len(orders),
            "Kept",
        ),
        (
            "Items with free freight",
            int((items["freight_value"] == 0).sum()),
            len(items),
            "Kept: free freight is an offer, not an error",
        ),
        (
            "Items that repeat another item of the order",
            int(repeated.sum()),
            len(items),
            "Kept: the source has one row per piece",
        ),
        (
            "Items without a known distance",
            int(items["distance_km"].isna().sum()),
            len(items),
            "Left out of distance analysis",
        ),
        (
            "Payments with 0 installments",
            int((payments["payment_installments"] == 0).sum()),
            len(payments),
            "Left out of installment analysis",
        ),
    ]
    return pd.DataFrame(rows, columns=["case", "rows", "of", "treatment"])


def date_coverage(orders: pd.DataFrame) -> dict[str, object]:
    """First and last purchase, and how many days in between have no order."""
    dates = orders["purchase_date"].dropna()
    if dates.empty:
        return {"first": None, "last": None, "days": 0, "days_without_orders": 0}
    first, last = dates.min(), dates.max()
    days = int((last - first).days) + 1
    return {
        "first": first.date(),
        "last": last.date(),
        "days": days,
        "days_without_orders": days - int(np.unique(dates.dt.normalize()).size),
    }
