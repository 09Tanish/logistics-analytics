"""``olist-eda`` on SYNTHETIC data in the ``olist_test_*`` schemas."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from eda_model import sample_dataset
from helpers import TEST_PREFIX, load_ci_script, reset_test_schemas
from olist_analytics import kpi_export, pipeline
from olist_analytics.config import Settings, load_settings
from olist_analytics.db import make_engine, quote_identifier
from olist_analytics.eda import reconciliation, run_eda
from olist_analytics.eda.data_loader import load_dataset

pytestmark = pytest.mark.integration

verify_eda = load_ci_script("verify_eda")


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
def engine(settings: Settings, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    """The pipeline account, after a complete run on the sample."""
    eng = make_engine(settings)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"MySQL not reachable: {exc.orig}")
    reset_test_schemas(eng, settings)
    reports = str(tmp_path_factory.mktemp("reports"))
    options = ["--sample", "--schema-prefix", TEST_PREFIX, "--reports", reports]
    assert pipeline.main(["run", *options]) == 0
    yield eng
    eng.dispose()


def _run(folder: Path) -> int:
    return run_eda.main(["--schema-prefix", TEST_PREFIX, "--output", str(folder)])


def test_the_loader_returns_what_the_files_hold(
    engine: Engine, settings: Settings, sample_dir: Path
) -> None:
    reader = kpi_export.bi_settings(settings)
    bi = make_engine(reader)
    try:
        with bi.connect() as conn:
            loaded = load_dataset(conn, reader.db, is_synthetic=True)
    finally:
        bi.dispose()
    expected = sample_dataset(sample_dir)
    # Generated keys, and positions that the staging layer cleans in its own way.
    ignored = {"order_key", "product_key", "distance_km"}
    for name in ("orders", "items", "payments"):
        found, wanted = getattr(loaded, name), getattr(expected, name)
        assert list(found.columns) == list(wanted.columns)
        columns = [c for c in found.columns if c not in ignored and not c.endswith(("itude",))]
        pd.testing.assert_frame_equal(
            found[columns].astype({c: str for c in columns if found[c].dtype == "category"}),
            wanted[columns].astype({c: str for c in columns if found[c].dtype == "category"}),
            check_dtype=False,
            check_exact=False,
            rtol=0,
            atol=1e-9,
        )
    assert loaded.items["distance_km"].notna().sum() > 100
    assert not [r for r in reconciliation.reconcile(loaded) if r.differences]
    assert {t.name: t.rows for t in loaded.tables}["fact_orders"] == 400
    assert all(t.duplicate_rows == 0 for t in loaded.tables)
    assert all(r.orphans == 0 for r in loaded.relations)


def test_the_output_equals_the_committed_reports(engine: Engine, tmp_path: Path) -> None:
    assert _run(tmp_path) == 0
    assert verify_eda.chart_problems(tmp_path) == []
    assert verify_eda.text_problems(tmp_path) == []


def test_the_analysis_changes_nothing(engine: Engine, settings: Settings, tmp_path: Path) -> None:
    def state() -> list[object]:
        with engine.connect() as conn:
            tables = conn.execute(
                text(
                    "SELECT table_schema, table_name FROM information_schema.tables "
                    "WHERE table_schema LIKE :p AND table_type = 'BASE TABLE' ORDER BY 1, 2"
                ),
                {"p": f"{TEST_PREFIX}%"},
            ).all()
            return [
                (
                    schema,
                    name,
                    conn.execute(
                        text(f"SELECT COUNT(*) FROM `{schema}`.{quote_identifier(name)}")
                    ).scalar_one(),
                )
                for schema, name in tables
            ]

    before = state()
    assert before
    assert _run(tmp_path) == 0
    assert state() == before


def test_data_with_a_failed_check_is_not_analysed(
    engine: Engine, settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log = f"{quote_identifier(settings.db.staging_schema)}.dq_run_log"
    with engine.begin() as conn:
        run = conn.execute(text(f"SELECT MAX(dq_run_id) FROM {log}")).scalar_one()
        conn.execute(text(f"UPDATE {log} SET failed = 1 WHERE dq_run_id = :r"), {"r": run})
    try:
        assert _run(tmp_path / "out") == 1
        assert "Failed data-quality checks" in capsys.readouterr().err
        assert not (tmp_path / "out").exists()
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"UPDATE {log} SET failed = 0 WHERE dq_run_id = :r"), {"r": run})


def test_original_data_is_labelled_as_such(
    engine: Engine, settings: Settings, tmp_path: Path
) -> None:
    """The label follows the audit log of the load, not the name of the schema."""
    log = f"{quote_identifier(settings.db.staging_schema)}.staging_run_log"
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE {log} SET is_synthetic = 0"))
    try:
        assert _run(tmp_path) == 0
        report = (tmp_path / "eda_report_original.md").read_text(encoding="utf-8")
        assert "**Dataset:** original Olist data" in report
        with engine.connect() as conn, pytest.raises(kpi_export.ExportError, match="synthetic"):
            kpi_export.checked_run(conn, settings.db)  # the dashboard still refuses it
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"UPDATE {log} SET is_synthetic = 1"))
