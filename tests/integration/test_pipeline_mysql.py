"""End-to-end pipeline tests against MySQL, using the SYNTHETIC sample only.

Every test runs in the ``olist_test_*`` schemas, which are emptied first, so
the real ``olist_raw``/``olist_staging``/``olist_warehouse`` schemas are never
touched. Skipped unless MySQL and OLIST_DB_PASSWORD are available.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from olist_analytics.config import LAYERS, Settings, load_settings
from olist_analytics.db import make_engine, quote_identifier
from olist_analytics.ddl import RAW_COLLATION
from olist_analytics.ingestion import IngestionError, ingest_directory, init_raw_layer
from olist_analytics.quality import run_quality, write_report
from olist_analytics.schemas import ALL_TABLES
from olist_analytics.staging import init_staging_audit, run_staging
from olist_analytics.synthetic import MANIFEST_NAME
from olist_analytics.warehouse import run_warehouse

pytestmark = pytest.mark.integration

TEST_PREFIX = "olist_test"


@pytest.fixture(scope="module")
def settings() -> Settings:
    loaded = load_settings()
    if not loaded.db.has_usable_password:
        pytest.skip("OLIST_DB_PASSWORD not configured; MySQL integration tests skipped.")
    return replace(loaded, db=loaded.db.with_schema_prefix(TEST_PREFIX))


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


def _reset(engine: Engine, settings: Settings) -> None:
    """Drop every table in the three test schemas."""
    assert all(settings.db.schema_for(layer).startswith(TEST_PREFIX) for layer in LAYERS)
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for layer in LAYERS:
            schema = settings.db.schema_for(layer)
            tables = conn.execute(
                text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
                {"s": schema},
            ).scalars()
            for table in list(tables):
                conn.execute(
                    text(f"DROP TABLE {quote_identifier(schema)}.{quote_identifier(table)}")
                )
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))


@pytest.fixture
def fresh(engine: Engine, settings: Settings) -> Engine:
    _reset(engine, settings)
    init_raw_layer(engine, settings.db, settings.project_root)
    init_staging_audit(engine, settings.db, settings.project_root)
    return engine


def _scalar(engine: Engine, sql: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(sql)).scalar_one())


def _copy_sample(sample_dir: Path, tmp_path: Path) -> Path:
    target = tmp_path / "sample"
    shutil.copytree(sample_dir, target)
    return target


def test_ingestion_loads_all_files_and_is_idempotent(
    fresh: Engine, settings: Settings, sample_dir: Path
) -> None:
    first = ingest_directory(fresh, settings.db, sample_dir, allow_synthetic=True)
    assert [r.status for r in first] == ["succeeded"] * len(ALL_TABLES)
    assert all(r.rows_rejected == 0 for r in first)
    second = ingest_directory(fresh, settings.db, sample_dir, allow_synthetic=True)
    assert [r.status for r in second] == ["skipped"] * len(ALL_TABLES)
    raw = quote_identifier(settings.db.raw_schema)
    for result in first:
        rows = _scalar(fresh, f"SELECT COUNT(*) FROM {raw}.{quote_identifier(result.table)}")
        assert rows == result.rows_loaded, result.table  # skipped loads added nothing
    assert _scalar(fresh, f"SELECT COUNT(*) FROM {raw}.etl_load_log WHERE is_synthetic = 1") == 18


def test_raw_layer_preserves_values_exactly(
    fresh: Engine, settings: Settings, sample_dir: Path
) -> None:
    ingest_directory(fresh, settings.db, sample_dir, allow_synthetic=True)
    raw = quote_identifier(settings.db.raw_schema)
    zero_led = _scalar(
        fresh,
        f"SELECT COUNT(*) FROM {raw}.customers WHERE customer_zip_code_prefix LIKE '0%'",
    )
    assert zero_led > 0
    collations = _scalar(
        fresh,
        "SELECT COUNT(*) FROM information_schema.tables "
        f"WHERE table_schema = '{settings.db.raw_schema}' AND table_collation <> '{RAW_COLLATION}' "
        "AND table_name NOT LIKE 'etl%'",
    )
    assert collations == 0


def test_real_data_cannot_be_mixed_into_synthetic_schemas(
    fresh: Engine, settings: Settings, sample_dir: Path, tmp_path: Path
) -> None:
    ingest_directory(fresh, settings.db, sample_dir, allow_synthetic=True)
    real_like = _copy_sample(sample_dir, tmp_path)
    (real_like / MANIFEST_NAME).unlink()
    for table in ALL_TABLES:  # new bytes: no synthetic fingerprint matches any more
        with (real_like / table.file_name).open("ab") as handle:
            handle.write(b"\n")
    with pytest.raises(IngestionError, match="refusing to load real data"):
        ingest_directory(fresh, settings.db, real_like)


def test_manifestless_synthetic_copy_is_still_synthetic(
    fresh: Engine, settings: Settings, sample_dir: Path, tmp_path: Path
) -> None:
    copy = _copy_sample(sample_dir, tmp_path)
    (copy / MANIFEST_NAME).unlink()
    with pytest.raises(IngestionError, match="SYNTHETIC data; refusing"):
        ingest_directory(fresh, settings.db, copy)
    results = ingest_directory(fresh, settings.db, copy, allow_synthetic=True)
    assert [r.status for r in results] == ["succeeded"] * len(ALL_TABLES)
    raw = quote_identifier(settings.db.raw_schema)
    assert _scalar(fresh, f"SELECT COUNT(*) FROM {raw}.etl_load_log WHERE is_synthetic = 0") == 0


def test_malformed_records_are_rejected_and_ratio_enforced(
    fresh: Engine, settings: Settings, sample_dir: Path, tmp_path: Path
) -> None:
    # A real-like dataset (not synthetic: every file differs from the fingerprints),
    # since a modified synthetic folder is refused before loading.
    source = _copy_sample(sample_dir, tmp_path)
    (source / MANIFEST_NAME).unlink()
    for table in ALL_TABLES:
        with (source / table.file_name).open("ab") as handle:
            handle.write(b"\n")
    sellers = source / "olist_sellers_dataset.csv"
    with sellers.open("ab") as handle:
        handle.write(b"only,three,fields\n")
    with pytest.raises(IngestionError, match=r"1 of 26 records rejected \(3\.85%\)"):
        ingest_directory(fresh, settings.db, source, allow_synthetic=True)  # default limit: 1%
    log = quote_identifier(settings.db.raw_schema) + ".etl_load_log"
    assert _scalar(fresh, f"SELECT COUNT(*) FROM {log} WHERE status = 'failed'") == 1
    raw = quote_identifier(settings.db.raw_schema)
    assert _scalar(fresh, f"SELECT COUNT(*) FROM {raw}.sellers") == 0  # atomic: nothing loaded
    assert _scalar(fresh, f"SELECT COUNT(*) FROM {raw}.etl_load_rejects") == 1  # evidence kept

    retry = {
        r.table: r for r in ingest_directory(fresh, settings.db, source, 0.5, allow_synthetic=True)
    }
    assert retry["sellers"].status == "succeeded"
    assert retry["sellers"].rows_rejected == 1
    assert retry["customers"].status == "skipped"
    assert _scalar(fresh, f"SELECT COUNT(*) FROM {raw}.sellers") == 25


def test_full_pipeline_on_synthetic_data(
    fresh: Engine, settings: Settings, sample_dir: Path, tmp_path: Path
) -> None:
    db = settings.db
    ingest_directory(fresh, db, sample_dir, allow_synthetic=True)
    staging = run_staging(fresh, db, settings.project_root)
    assert staging.is_synthetic
    for stats in staging.stats:
        assert stats.raw_rows == (
            stats.staged_rows + stats.exact_duplicates_removed + stats.quarantined_rows
        ), stats.table

    warehouse = run_warehouse(fresh, db, settings.project_root)
    stg = quote_identifier(db.staging_schema)
    dw = quote_identifier(db.warehouse_schema)
    assert warehouse.row_counts["fact_orders"] == _scalar(
        fresh, f"SELECT COUNT(*) FROM {stg}.orders"
    )
    assert warehouse.row_counts["fact_order_items"] == _scalar(
        fresh, f"SELECT COUNT(*) FROM {stg}.order_items"
    )
    # No fan-out: order-level totals equal line-level totals.
    items_total = f"SELECT ROUND(SUM(items_price_total) * 100) FROM {dw}.fact_orders"
    lines_total = f"SELECT ROUND(SUM(price) * 100) FROM {dw}.fact_order_items"
    assert _scalar(fresh, items_total) == _scalar(fresh, lines_total)
    paid_total = f"SELECT ROUND(SUM(payment_total) * 100) FROM {dw}.fact_orders"
    payments_total = f"SELECT ROUND(SUM(payment_value) * 100) FROM {dw}.fact_payments"
    assert _scalar(fresh, paid_total) == _scalar(fresh, payments_total)

    report = run_quality(fresh, db)
    assert report.is_synthetic
    assert report.summary["total"] == 156
    assert report.summary["failed"] == 0, [
        r.check_id for r in report.results if r.status == "failed"
    ]
    md_path, json_path = write_report(report, tmp_path, "data_quality_report_synthetic")
    assert "SYNTHETIC" in md_path.read_text(encoding="utf-8").upper()
    committed = settings.project_root / "docs" / "reports"
    # The committed synthetic report must be reproducible from a fresh build.
    assert md_path.read_bytes() == (committed / md_path.name).read_bytes()
    assert json_path.read_bytes() == (committed / json_path.name).read_bytes()
    assert _scalar(fresh, f"SELECT COUNT(*) FROM {stg}.dq_check_results") == 156


def test_staging_rebuild_is_repeatable(fresh: Engine, settings: Settings, sample_dir: Path) -> None:
    ingest_directory(fresh, settings.db, sample_dir, allow_synthetic=True)
    first = run_staging(fresh, settings.db, settings.project_root)
    second = run_staging(fresh, settings.db, settings.project_root)
    assert second.run_id > first.run_id
    assert first.stats == second.stats
    assert (first.issues, first.quarantined) == (second.issues, second.quarantined)


def test_pipeline_cli_refuses_sample_without_prefix(capsys: pytest.CaptureFixture[str]) -> None:
    from olist_analytics.pipeline import main

    assert main(["ingest", "--sample"]) == 2
    assert "--schema-prefix" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["ingest", "run"])
def test_pipeline_cli_refuses_synthetic_source_without_prefix(
    sample_dir: Path, command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    from olist_analytics.pipeline import main

    assert main([command, "--source", str(sample_dir)]) == 2
    assert "SYNTHETIC" in capsys.readouterr().err
