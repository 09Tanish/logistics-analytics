"""Keep the documentation in step with the code."""

from __future__ import annotations

import re
from pathlib import Path

from olist_analytics.cleaning import RULES
from olist_analytics.quality import all_checks
from olist_analytics.warehouse import WAREHOUSE_TABLES

DOCS = Path(__file__).parents[1] / "docs"
SQL = Path(__file__).parents[1] / "sql"


def _read(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def test_every_cleaning_rule_is_documented() -> None:
    text = _read("CLEANING_RULES.md")
    missing = [rule for rule in RULES if f"`{rule}`" not in text]
    assert not missing, missing


def test_data_dictionary_covers_every_staging_and_warehouse_table() -> None:
    text = _read("DATA_DICTIONARY.md")
    ddl = "\n".join(p.read_text("utf-8") for p in sorted((SQL / "staging").glob("*.sql")))
    staging_tables = set(re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?\{\{staging\}\}\.(\w+)", ddl))
    assert staging_tables
    for table in sorted(staging_tables | set(WAREHOUSE_TABLES)):
        assert f"### `{table}`" in text, table


def test_dimensional_model_lists_every_warehouse_table() -> None:
    text = _read("DIMENSIONAL_MODEL.md")
    for table in WAREHOUSE_TABLES:
        assert f"`{table}`" in text, table


def test_data_quality_doc_matches_catalogue_size() -> None:
    assert f"Catalogue ({len(all_checks())} checks)" in _read("DATA_QUALITY.md")


def test_every_document_states_the_right_number_of_checks() -> None:
    paths = [*DOCS.glob("*.md"), DOCS.parent / "README.md"]
    claims = {
        (path.name, int(number))
        for path in paths
        for number in re.findall(
            r"\b(\d+) (?:automated |data-quality )?checks\b", path.read_text("utf-8")
        )
    }
    assert {name for name, _ in claims} >= {"README.md", "DATA_ENGINEERING.md", "DATA_QUALITY.md"}
    assert {number for _, number in claims} == {len(all_checks())}, claims


def test_committed_reports_are_labelled_synthetic() -> None:
    reports = sorted((DOCS / "reports").glob("*_report_*"))
    assert reports
    for path in reports:
        assert path.stem.endswith("_synthetic"), path.name
        assert "SYNTHETIC" in path.read_text(encoding="utf-8"), path.name
