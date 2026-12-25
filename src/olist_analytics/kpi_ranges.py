"""The KPI views for a part of the time: any range of whole months.

A KPI view covers all orders, and a view takes no parameters. For a range, the view's
own SELECT in ``sql/warehouse/04_kpi_views.sql`` therefore runs on the orders, items
and payments of these months only. So every KPI keeps one definition, the database
does all the calculating, and a ratio always divides the totals of the range.
"""

from __future__ import annotations

import re
from pathlib import Path

from olist_analytics.config import DatabaseSettings
from olist_analytics.db import render_sql, split_sql_statements
from olist_analytics.ingestion import sql_dir
from olist_analytics.warehouse import KPI_VIEWS

# A range needs no calculation in these views: it is a choice of their rows.
MONTH_VIEWS = ("kpi_by_month", "kpi_delivery_stages_by_month")
RANGE_VIEWS = tuple(view for view in KPI_VIEWS if view not in MONTH_VIEWS)

# The sources of the KPI views, reduced to the months ``:first`` to ``:last``.
_SOURCES = {
    "order_measures": """
        SELECT * FROM {{warehouse}}.order_measures
        WHERE calendar_month BETWEEN :first AND :last""",
    "fact_order_items": """
        SELECT * FROM {{warehouse}}.fact_order_items
        WHERE purchase_date_key IN (
            SELECT date_key FROM {{warehouse}}.dim_date
            WHERE calendar_month BETWEEN :first AND :last)""",
    "fact_payments": """
        SELECT * FROM {{warehouse}}.fact_payments
        WHERE purchase_date_key IN (
            SELECT date_key FROM {{warehouse}}.dim_date
            WHERE calendar_month BETWEEN :first AND :last)""",
}
_VIEW_RE = re.compile(r"CREATE .*?VIEW \{\{warehouse\}\}\.(\w+) AS\n(SELECT\b.*)", re.DOTALL)
_TABLE_RE = re.compile(r"\{\{warehouse\}\}\.(\w+)")


def range_queries(project_root: Path, db: DatabaseSettings) -> dict[str, str]:
    """The query of each of the ``RANGE_VIEWS`` for the months ``:first`` to ``:last``.

    Common table expressions with the names of the sources take their places.

    Raises:
        ValueError: a view reads anything else than these sources and the dimensions,
            so its KPIs would not follow the range.
    """
    script = (sql_dir(project_root) / "warehouse" / "04_kpi_views.sql").read_text("utf-8")
    views = {}
    for statement in split_sql_statements(script):
        if match := _VIEW_RE.fullmatch(statement):
            views[match[1]] = match[2]
    queries = {}
    for view in RANGE_VIEWS:
        tables = set(_TABLE_RE.findall(views[view]))
        used = [source for source in _SOURCES if source in tables]
        others = sorted(t for t in tables - set(used) if not t.startswith("dim_"))
        if others or not used:
            raise ValueError(f"No rule picks the months of {view}: {others}")
        select = _TABLE_RE.sub(lambda m: m[1] if m[1] in _SOURCES else m[0], views[view])
        months = ",\n".join(f"{source} AS ({_SOURCES[source]})" for source in used)
        queries[view] = render_sql(f"WITH {months}\n{select}", db)
    return queries
