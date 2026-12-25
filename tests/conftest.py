"""Shared pytest fixtures."""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

import kpi_model
from helpers import load_ci_script
from olist_analytics.schemas import ALL_TABLES, SOURCE_ENCODING
from olist_analytics.synthetic import SampleFile, render_sample

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """With ``OLIST_REQUIRE_DB_TESTS=1`` (CI), a skipped database test is a failure.

    Integration tests skip when no server is configured, which is right on a
    developer's machine but would let CI pass without testing anything. Expected
    failures (xfail) stay what they are: known gaps, reported as such.
    """
    report = yield
    if (
        report.skipped
        and not hasattr(report, "wasxfail")
        and os.environ.get("OLIST_REQUIRE_DB_TESTS") == "1"
        and item.get_closest_marker("integration")
        and not item.get_closest_marker("real_data")
    ):
        report.outcome = "failed"
        report.longrepr = f"Skipped although OLIST_REQUIRE_DB_TESTS=1: {report.longrepr}"
    return report


@pytest.fixture(scope="session")
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def sample_dir() -> Path:
    """The committed synthetic sample folder."""
    return PROJECT_ROOT / "data" / "sample"


@pytest.fixture(scope="session")
def rendered_sample() -> list[SampleFile]:
    """A freshly generated synthetic sample, in memory (default seed)."""
    return render_sample()


@pytest.fixture(scope="session")
def sample_tables(rendered_sample: list[SampleFile]) -> dict[str, list[dict[str, str]]]:
    """Synthetic rows parsed with the csv module: ``{table_name: [row_dict, ...]}``."""
    by_file = {f.name: f for f in rendered_sample}
    tables: dict[str, list[dict[str, str]]] = {}
    for schema in ALL_TABLES:
        text = by_file[schema.file_name].content.decode(SOURCE_ENCODING)
        tables[schema.name] = list(csv.DictReader(io.StringIO(text, newline="")))
    return tables


# ---------------------------------------------------------------- the dashboard
@pytest.fixture(scope="session")
def dashboard_export(sample_dir: Path) -> dict[str, Any]:
    """The dashboard's data without a database: do not change it, copy it."""
    return {
        **load_ci_script("verify_dashboard").committed_export(),
        **kpi_model.export(kpi_model.read_sample(sample_dir)),
        "run_finished_at_utc": "2026-01-02T03:04:05Z",
        "database": "MySQL 8.0",
    }


@pytest.fixture(scope="session")
def browser() -> str:
    """The path of Chrome or Chromium."""
    found = load_ci_script("verify_dashboard").find_browser()
    if found is None and os.environ.get("OLIST_REQUIRE_BROWSER") != "1":
        pytest.skip("Google Chrome or Chromium not found; the page itself is not tested.")
    assert found is not None, "OLIST_REQUIRE_BROWSER=1 but there is no browser"
    return str(found)
