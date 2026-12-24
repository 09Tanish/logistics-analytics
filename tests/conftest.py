"""Shared pytest fixtures."""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Generator
from pathlib import Path

import pytest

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
