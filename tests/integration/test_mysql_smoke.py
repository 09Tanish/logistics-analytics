"""MySQL connectivity smoke tests.

Skipped unless a real OLIST_DB_PASSWORD is configured (via .env or the
environment) and the server is reachable. Run on their own with:

    pytest -m integration
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from olist_analytics.config import Settings, load_settings
from olist_analytics.db import make_engine

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def settings() -> Settings:
    loaded = load_settings()
    if not loaded.db.has_usable_password:
        pytest.skip("OLIST_DB_PASSWORD not configured; MySQL integration tests skipped.")
    return loaded


@pytest.fixture(scope="module")
def engine(settings: Settings) -> Iterator[Engine]:
    eng = make_engine(settings)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"MySQL not reachable: {exc.orig}")
    yield eng
    eng.dispose()


def test_server_is_mysql_8_or_newer(engine: Engine) -> None:
    with engine.connect() as conn:
        version = conn.execute(text("SELECT VERSION()")).scalar_one()
    assert int(str(version).split(".")[0]) >= 8, version


def test_project_schemas_exist_with_utf8mb4(engine: Engine, settings: Settings) -> None:
    query = text(
        "SELECT schema_name, default_character_set_name "
        "FROM information_schema.schemata WHERE schema_name IN (:raw, :dw)"
    )
    with engine.connect() as conn:
        result = conn.execute(query, {"raw": settings.db.raw_schema, "dw": settings.db.dw_schema})
        rows = {str(name): str(charset) for name, charset in result}
    assert rows == {settings.db.raw_schema: "utf8mb4", settings.db.dw_schema: "utf8mb4"}


@pytest.mark.parametrize("layer", ["raw", "dw"])
def test_app_user_can_create_and_drop_tables(settings: Settings, layer: str) -> None:
    eng = make_engine(settings, layer)  # type: ignore[arg-type]
    try:
        with eng.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS _smoke_test"))
            conn.execute(text("CREATE TABLE _smoke_test (id INT PRIMARY KEY, note VARCHAR(20))"))
            conn.execute(text("INSERT INTO _smoke_test VALUES (1, 'São Paulo ✓')"))
            note = conn.execute(text("SELECT note FROM _smoke_test")).scalar_one()
            conn.execute(text("DROP TABLE _smoke_test"))
    finally:
        eng.dispose()
    assert note == "São Paulo ✓"


def test_app_user_has_no_global_privileges(engine: Engine) -> None:
    with engine.connect() as conn:
        grants = [row[0] for row in conn.execute(text("SHOW GRANTS"))]
    global_grants = [g for g in grants if " ON *.* " in g]
    assert all(g.startswith("GRANT USAGE ON *.*") for g in global_grants), global_grants
