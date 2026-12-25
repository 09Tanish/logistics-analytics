"""Build the warehouse star schema and its KPI views from the staging layer.

The warehouse is fully derived from staging, so it is rebuilt on every run:
``sql/warehouse/01_warehouse_tables.sql`` (drop and create), then
``02_load_dimensions.sql``, ``03_load_facts.sql`` and ``04_kpi_views.sql``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, text

from olist_analytics.config import DatabaseSettings
from olist_analytics.db import quote_identifier, run_sql_file
from olist_analytics.ingestion import sql_dir
from olist_analytics.logging_utils import get_logger

log = get_logger(__name__)

WAREHOUSE_SCRIPTS: tuple[str, ...] = (
    "01_warehouse_tables.sql",
    "02_load_dimensions.sql",
    "03_load_facts.sql",
    "04_kpi_views.sql",
)
WAREHOUSE_TABLES: tuple[str, ...] = (
    "dim_date",
    "dim_customer",
    "dim_seller",
    "dim_product",
    "fact_orders",
    "fact_order_items",
    "fact_payments",
    "fact_reviews",
)
KPI_VIEWS: tuple[str, ...] = (
    "kpi_overview",
    "kpi_by_month",
    "kpi_by_customer_state",
    "kpi_delivery_stages_by_month",
    "kpi_by_route",
    "kpi_by_seller",
    "kpi_by_category",
    "kpi_by_delivery_result",
    "kpi_by_payment_type",
    "kpi_by_order_status",
)
# The rows behind the KPIs, for drill-down.
DETAIL_VIEWS: tuple[str, ...] = ("detail_orders", "detail_items", "detail_payments")


class WarehouseError(RuntimeError):
    """Raised when the warehouse cannot be built."""


@dataclass(frozen=True, slots=True)
class WarehouseResult:
    row_counts: dict[str, int]


def run_warehouse(engine: Engine, db: DatabaseSettings, project_root: Path) -> WarehouseResult:
    """Rebuild every warehouse table and KPI view; return the row counts of the tables."""
    folder = sql_dir(project_root) / "warehouse"
    try:
        for script in WAREHOUSE_SCRIPTS:
            with engine.begin() as conn:
                count = run_sql_file(conn, folder / script, db)
            log.info("Warehouse script %s: %d statements", script, count)
    except Exception as exc:
        raise WarehouseError(f"Warehouse build failed in {script}: {exc}") from exc

    counts: dict[str, int] = {}
    with engine.connect() as conn:
        for table in WAREHOUSE_TABLES:
            target = f"{quote_identifier(db.warehouse_schema)}.{quote_identifier(table)}"
            counts[table] = int(conn.execute(text(f"SELECT COUNT(*) FROM {target}")).scalar_one())  # noqa: S608
            log.info("%-18s %8d rows", table, counts[table])
    return WarehouseResult(counts)
