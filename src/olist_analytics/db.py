"""SQLAlchemy engine factory for the project's MySQL schemas."""

from __future__ import annotations

from typing import Literal

from sqlalchemy import Engine, create_engine

from olist_analytics.config import Settings

SchemaLayer = Literal["raw", "dw"]


def make_engine(settings: Settings, layer: SchemaLayer | None = None, echo: bool = False) -> Engine:
    """Create an engine for the raw or warehouse schema (or none if ``layer`` is None).

    ``pool_pre_ping`` keeps long Power BI / notebook sessions resilient to
    MySQL's idle-connection timeout. The password never appears in the engine's
    string form: SQLAlchemy masks it.
    """
    schema = {"raw": settings.db.raw_schema, "dw": settings.db.dw_schema}.get(layer or "")
    return create_engine(
        settings.db.url(schema),
        pool_pre_ping=True,
        pool_recycle=3600,
        echo=echo,
    )
