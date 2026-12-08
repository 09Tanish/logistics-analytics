"""Shared pytest fixtures."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from olist_analytics.schemas import ALL_TABLES, SOURCE_ENCODING
from olist_analytics.synthetic import SampleFile, render_sample

PROJECT_ROOT = Path(__file__).resolve().parents[1]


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
