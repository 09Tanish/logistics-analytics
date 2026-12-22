"""Tests for the dataset profiler (run against the committed synthetic sample)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from olist_analytics.profiling import (
    DatasetProfile,
    profile_directory,
    render_markdown,
    write_profile,
)
from olist_analytics.schemas import ALL_TABLES

COMMITTED_REPORT_DIR = Path(__file__).parents[1] / "docs" / "reports"
STEM = "profiling_report_synthetic"


@pytest.fixture(scope="module")
def profile(sample_dir: Path) -> DatasetProfile:
    return profile_directory(sample_dir)


def test_profile_is_labelled_synthetic(profile: DatasetProfile) -> None:
    assert profile.is_synthetic
    assert "SYNTHETIC" in profile.source_label
    assert "SYNTHETIC" in render_markdown(profile)


def test_profile_covers_every_table_and_column(profile: DatasetProfile) -> None:
    assert set(profile.tables) == {t.name for t in ALL_TABLES}
    for table in ALL_TABLES:
        result = profile.tables[table.name]
        assert result["columns"] == len(table.columns)
        assert set(result["column_profiles"]) == set(table.column_names)
        assert result["file_format"]["rejected_records"] == 0


def test_profile_reports_keys_types_and_ranges(profile: DatasetProfile) -> None:
    orders = profile.tables["orders"]
    assert orders["primary_key"] == {
        "columns": ["order_id"],
        "duplicate_keys": 0,
        "blank_key_values": 0,
    }
    assert "order_id" in orders["single_column_key_candidates"]
    purchase = orders["column_profiles"]["order_purchase_timestamp"]
    assert purchase["date_range"]["min"] <= purchase["date_range"]["max"]
    price = profile.tables["order_items"]["column_profiles"]["price"]
    assert price["distribution"]["min"] <= price["distribution"]["median"]
    zip_profile = profile.tables["customers"]["column_profiles"]["customer_zip_code_prefix"]
    assert zip_profile["contract_type"] == "zip_prefix"
    assert zip_profile["min_length"] == 5  # leading zeros preserved as text


def test_relationships_report_cardinality(profile: DatasetProfile) -> None:
    by_child = {r["child"]: r for r in profile.relationships}
    items = by_child["order_items.order_id"]
    assert items["parent"] == "orders.order_id"
    assert items["orphan_rows"] == 0
    assert items["cardinality"] == "one-to-many"
    assert len(profile.relationships) == sum(len(t.foreign_keys) for t in ALL_TABLES)


def test_profile_is_deterministic(
    sample_dir: Path, profile: DatasetProfile, tmp_path: Path
) -> None:
    again = profile_directory(sample_dir)
    assert again.to_dict() == profile.to_dict()
    md_a, json_a = write_profile(profile, tmp_path / "a", STEM)
    md_b, json_b = write_profile(again, tmp_path / "b", STEM)
    assert md_a.read_bytes() == md_b.read_bytes()
    assert json_a.read_bytes() == json_b.read_bytes()
    assert b"\r\n" not in md_a.read_bytes()
    json.loads(json_a.read_text(encoding="utf-8"))


def test_committed_synthetic_report_is_reproducible(
    profile: DatasetProfile, tmp_path: Path
) -> None:
    """docs/reports holds the synthetic profile; regenerate it if this fails."""
    md_path, json_path = write_profile(profile, tmp_path, STEM)
    assert md_path.read_bytes() == (COMMITTED_REPORT_DIR / f"{STEM}.md").read_bytes()
    assert json_path.read_bytes() == (COMMITTED_REPORT_DIR / f"{STEM}.json").read_bytes()


def test_profile_cli(sample_dir: Path, tmp_path: Path) -> None:
    from olist_analytics.profiling import main

    source = tmp_path / "copy"
    shutil.copytree(sample_dir, source)
    assert main([str(source), "--output", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "profiling_report.md").is_file()
    (source / ALL_TABLES[0].file_name).unlink()
    assert main([str(source), "--output", str(tmp_path / "out")]) == 1
