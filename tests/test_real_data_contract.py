"""Optional: verify the ORIGINAL Olist files against the contract.

Skipped unless the original CSVs are present in OLIST_RAW_DATA_DIR (set in
.env or the environment). Intended for the local Windows machine:

    pytest -m real_data
"""

from __future__ import annotations

import pytest

from olist_analytics.config import load_settings
from olist_analytics.schemas import ALL_TABLES
from olist_analytics.source_files import check_source_dir

pytestmark = pytest.mark.real_data


def test_original_files_match_contract() -> None:
    raw_dir = load_settings().raw_data_dir
    if not raw_dir.is_dir() or not any((raw_dir / t.file_name).is_file() for t in ALL_TABLES):
        pytest.skip(f"Original Olist CSVs not found in {raw_dir}")
    failures = [r.describe() for r in check_source_dir(raw_dir) if not r.ok]
    assert not failures, "\n".join(failures)


def test_original_files_read_without_rejects() -> None:
    """Every record of the original files passes the reader's validation."""
    from olist_analytics.csv_reader import read_source_file
    from olist_analytics.synthetic import MANIFEST_NAME

    raw_dir = load_settings().raw_data_dir
    if not all((raw_dir / t.file_name).is_file() for t in ALL_TABLES):
        pytest.skip(f"Original Olist CSVs not found in {raw_dir}")
    assert not (raw_dir / MANIFEST_NAME).exists(), "OLIST_RAW_DATA_DIR holds synthetic data"
    for table in ALL_TABLES:
        result = read_source_file(raw_dir / table.file_name, table)
        assert result.rejects == [], (table.name, result.rejects[:3])
        assert len(result.records) > 0, table.name
