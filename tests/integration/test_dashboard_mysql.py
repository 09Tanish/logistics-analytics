"""``olist-dashboard`` on SYNTHETIC data in the ``olist_test_*`` schemas."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

import kpi_model
from helpers import TEST_PREFIX, load_ci_script, reset_test_schemas
from olist_analytics import dashboard, kpi_export, pipeline
from olist_analytics.config import Settings, load_settings
from olist_analytics.db import make_engine, quote_identifier
from olist_analytics.warehouse import KPI_VIEWS

pytestmark = pytest.mark.integration

verify_dashboard = load_ci_script("verify_dashboard")


@pytest.fixture(scope="module")
def settings() -> Settings:
    loaded = load_settings()
    if not loaded.db.has_usable_password:
        pytest.skip("OLIST_DB_PASSWORD not configured; MySQL integration tests skipped.")
    try:
        kpi_export.bi_settings(loaded)
    except kpi_export.ExportError as exc:
        pytest.skip(str(exc))
    return replace(loaded, db=loaded.db.with_schema_prefix(TEST_PREFIX))


@pytest.fixture(scope="module")
def reports(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("reports")


@pytest.fixture(scope="module")
def engine(settings: Settings, reports: Path) -> Iterator[Engine]:
    """A complete pipeline run on the sample, as in CI."""
    eng = make_engine(settings)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"MySQL not reachable: {exc.orig}")
    reset_test_schemas(eng, settings)
    assert _pipeline("run", reports, "--sample") == 0
    yield eng
    eng.dispose()


def _pipeline(command: str, reports: Path, *options: str) -> int:
    return pipeline.main(
        [command, "--schema-prefix", TEST_PREFIX, "--reports", str(reports), *options]
    )


def _build(site: Path) -> int:
    return dashboard.main(["--output", str(site)])


def _files(site: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in site.iterdir()}


def test_the_dashboard_holds_exactly_the_committed_reports(
    engine: Engine, settings: Settings, sample_dir: Path, tmp_path: Path
) -> None:
    assert _build(tmp_path) == 0
    files = _files(tmp_path)
    for db in (settings.db, kpi_export.bi_settings(settings).db):
        for private in (db.password, db.user, db.host):
            assert all(private.encode() not in content for content in files.values())
    assert files.keys() == {"index.html", "kpis.json"}
    assert files["kpis.json"].strip() in files["index.html"]
    export = json.loads(files["kpis.json"])
    assert verify_dashboard.data_problems(export) == []
    # Every range of months and every order, from the CSV files without a database.
    expected = kpi_model.export(kpi_model.read_sample(sample_dir))
    for part, tables in expected.items():
        for view, table in tables.items():
            assert export[part][view] == table, (part, view)


def test_a_failed_check_stops_the_build_and_keeps_the_last_good_page(
    engine: Engine,
    settings: Settings,
    reports: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    site, repaired = tmp_path / "site", tmp_path / "repaired"
    assert _build(site) == 0
    good = _files(site)
    capsys.readouterr()
    items = f"{quote_identifier(settings.db.warehouse_schema)}.fact_order_items"
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE {items} SET price = price + 1 LIMIT 1"))
    try:
        assert _pipeline("quality", reports) == 3
        assert _build(site) == 1
        output = capsys.readouterr()
        assert "olist-dashboard: Failed data-quality checks: " in output.err
        assert output.out == ""
        assert _files(site) == good
    finally:
        _pipeline("warehouse", reports)
    assert _pipeline("quality", reports) == 0
    assert _build(repaired) == 0
    # Nothing of the earlier runs appears, such as their warnings.
    assert verify_dashboard.data_problems(json.loads(_files(repaired)["kpis.json"])) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("UPDATE {}.staging_run_log SET is_synthetic = 0", "does not hold synthetic data"),
        ("UPDATE {}.staging_run_log SET status = 'running'", "status: running"),
        ("UPDATE {}.staging_run_log SET status = 'failed'", "status: failed"),
        (
            "INSERT INTO {}.staging_run_log (is_synthetic, raw_load_ids, status, started_at_utc)"
            " VALUES (1, '[]', 'succeeded', UTC_TIMESTAMP(6))",
            "has not been checked",
        ),
        ("UPDATE {}.dq_run_log SET staging_run_id = NULL", "has not been checked"),
        ("UPDATE {}.dq_run_log SET total_checks = 155, passed = 149", "155 of 156"),
        ("UPDATE {}.dq_run_log SET failed = 1", "Failed data-quality checks: 1"),
    ],
)
def test_only_a_synthetic_run_that_passed_every_check_may_be_shown(
    engine: Engine, settings: Settings, change: str, message: str
) -> None:
    with engine.connect() as conn:
        assert kpi_export.checked_run(conn, settings.db).total == 156
        conn.execute(text(change.format(quote_identifier(settings.db.staging_schema))))
        with pytest.raises(kpi_export.ExportError, match=message):
            kpi_export.checked_run(conn, settings.db)
        conn.rollback()


def test_a_run_that_finishes_during_the_export_stops_it(
    engine: Engine,
    reports: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    read = kpi_export._read

    def rows(*args: Any) -> dict[str, Any]:
        if args[-1] == KPI_VIEWS[0]:
            assert _pipeline("quality", reports) == 0
        return read(*args)

    monkeypatch.setattr(kpi_export, "_read", rows)
    assert _build(tmp_path / "site") == 1
    assert "Another pipeline run finished during the export" in capsys.readouterr().err
    assert not (tmp_path / "site").exists()


def test_the_kpis_are_read_with_the_read_only_account(
    engine: Engine,
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    user = kpi_export.bi_settings(settings).db.user
    wrong = "not-" + "the-password"
    monkeypatch.setenv("OLIST_DB_BI_PASSWORD", wrong)
    assert _build(tmp_path / "site") == 1
    error = capsys.readouterr().err
    assert f"Access denied for user '{user}'" in error
    assert wrong not in error
    assert not (tmp_path / "site").exists()


def test_without_data_the_command_says_how_to_load_it(
    engine: Engine,
    settings: Settings,
    reports: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    site = tmp_path / "site"
    reset_test_schemas(engine, settings)
    try:
        assert _build(site) == 1
        no_tables = capsys.readouterr().err
        assert _pipeline("init-db", reports) == 0
        capsys.readouterr()
        assert _build(site) == 1
        empty_tables = capsys.readouterr().err
    finally:
        _pipeline("run", reports, "--sample")
    assert kpi_export.LOAD_SAMPLE in no_tables
    assert kpi_export.LOAD_SAMPLE in empty_tables
    assert not site.exists()
