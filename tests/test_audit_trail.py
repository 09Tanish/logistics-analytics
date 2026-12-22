"""Traceability of record issues and the exact-duplicate audit (no database needed)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import pytest

from olist_analytics.cleaning import (
    RULES,
    DuplicateGroup,
    Issue,
    build_staging,
    clean_table,
    duplicate_row_hash,
    find_duplicate_groups,
    normalize_place_name,
    raw_frame,
)
from olist_analytics.csv_reader import read_source_file
from olist_analytics.schemas import ALL_TABLES, get_table


@pytest.fixture(scope="module")
def synthetic_raw(sample_dir: Path) -> dict[str, pd.DataFrame]:
    frames = {}
    for table in ALL_TABLES:
        read = read_source_file(sample_dir / table.file_name, table)
        frames[table.name] = raw_frame(table, read.record_numbers, read.records)
    return frames


def _geo(*rows: tuple[str, str, str, str, str]) -> pd.DataFrame:
    table = get_table("geolocation")
    return raw_frame(table, range(1, len(rows) + 1), rows)


A = ("01001", "-23.5", "-46.6", "sao paulo", "SP")
B = ("20000", "-22.9", "-43.2", "rio de janeiro", "RJ")
C = ("30000", "-19.9", "-43.9", "belo horizonte", "MG")


# ---------------------------------------------------------------- record issues
def test_issue_keeps_legacy_fields_and_defaults() -> None:
    issue = Issue("orders", "k", "col", "BLANK_TO_NULL", "info", "", "set NULL")
    assert (issue.table, issue.record_key, issue.column, issue.rule_id) == (
        "orders",
        "k",
        "col",
        "BLANK_TO_NULL",
    )
    assert (issue.severity, issue.observed_value, issue.action) == ("info", "", "set NULL")
    assert issue.origin == "source"
    assert issue.traced_table == "orders"
    assert issue.description == RULES["BLANK_TO_NULL"]


def test_every_issue_traces_to_its_raw_record(synthetic_raw: dict[str, pd.DataFrame]) -> None:
    build = build_staging(synthetic_raw)
    assert build.issues
    for issue in build.issues:
        assert issue.rule_id in RULES
        assert issue.record_number is not None, issue
        raw = synthetic_raw[issue.traced_table]
        matches = raw[raw["_record_number"] == issue.record_number]
        assert len(matches) == 1, issue
        row = matches.iloc[0]
        table = get_table(issue.traced_table)
        if issue.origin == "source":
            assert issue.traced_table == issue.table
            if table.primary_key:  # the logged key is the record's own raw key
                expected = "|".join(str(row[c]) for c in table.primary_key)[:100]
                assert issue.record_key == expected, issue
            else:
                assert issue.record_key == f"record {issue.record_number}"
            if issue.column and issue.column in table.column_names and not issue.observed_value:
                assert str(row[issue.column]).strip() == "", issue


def test_pipeline_rows_trace_to_first_referencing_product(
    synthetic_raw: dict[str, pd.DataFrame],
) -> None:
    build = build_staging(synthetic_raw)
    pipeline = [i for i in build.issues if i.origin == "pipeline"]
    assert pipeline, "the synthetic sample should exercise supplemental translations"
    products = synthetic_raw["products"]
    categories = products["product_category_name"].map(
        lambda v: normalize_place_name(v) if v.strip() else ""
    )
    translation = build.tables["category_translation"].frame
    for issue in pipeline:
        assert issue.table == "category_translation"
        assert issue.source_table == "products"
        assert issue.rule_id in {"CATEGORY_TRANSLATION_SUPPLEMENTED", "CATEGORY_UNTRANSLATED"}
        referencing = products.loc[categories == issue.record_key, "_record_number"]
        assert issue.record_number == int(referencing.min())
        added = translation[translation["product_category_name"] == issue.record_key]
        assert list(added["is_supplemental"]) == [1]
        assert added["_record_number"].isna().all()


def test_source_issues_never_point_to_added_rows(
    synthetic_raw: dict[str, pd.DataFrame],
) -> None:
    build = build_staging(synthetic_raw)
    for issue in build.issues:
        if issue.table == "category_translation" and issue.origin == "source":
            assert issue.record_number in set(
                synthetic_raw["category_translation"]["_record_number"]
            )


# ---------------------------------------------------------------- duplicate audit
def test_duplicate_row_hash_matches_mysql_json_array_format() -> None:
    expected = hashlib.sha256('["01001", "São Paulo", "a\\"b\\nc"]'.encode()).hexdigest()
    assert duplicate_row_hash(["01001", "São Paulo", 'a"b\nc']) == expected


def test_duplicate_groups_record_survivor_and_removed_positions() -> None:
    raw = _geo(A, B, A, C, A, B, C, ("40000", "0", "0", "x", "BA"))
    groups = find_duplicate_groups(raw, get_table("geolocation"))
    assert groups == [
        DuplicateGroup("geolocation", duplicate_row_hash(A), 1, (3, 5)),
        DuplicateGroup("geolocation", duplicate_row_hash(B), 2, (6,)),
        DuplicateGroup("geolocation", duplicate_row_hash(C), 4, (7,)),
    ]
    assert [g.copies_removed for g in groups] == [2, 1, 1]

    cleaned = clean_table(raw, "geolocation")
    assert cleaned.duplicate_groups == groups
    assert cleaned.exact_duplicates_removed == 4 == sum(g.copies_removed for g in groups)
    staged = set(cleaned.frame["_record_number"])
    assert {g.survivor_record_number for g in groups} <= staged
    assert not staged & {n for g in groups for n in g.removed_record_numbers}


def test_rows_differing_in_any_column_or_whitespace_are_not_duplicates() -> None:
    near = (A[0], A[1], A[2], A[3] + " ", A[4])  # trailing space: different raw value
    raw = _geo(A, near, (A[0], A[1], "-46.7", A[3], A[4]))
    assert find_duplicate_groups(raw, get_table("geolocation")) == []
    assert clean_table(raw, "geolocation").exact_duplicates_removed == 0


def test_no_duplicates_gives_no_groups(synthetic_raw: dict[str, pd.DataFrame]) -> None:
    cleaned = clean_table(synthetic_raw["orders"], "orders")
    assert cleaned.exact_duplicates_removed == 0
    assert cleaned.duplicate_groups == []


def test_duplicate_audit_is_reproducible_and_matches_counts(
    synthetic_raw: dict[str, pd.DataFrame],
) -> None:
    first = build_staging(synthetic_raw)
    second = build_staging({k: v.copy() for k, v in synthetic_raw.items()})
    assert first.duplicate_groups == second.duplicate_groups
    assert first.duplicate_groups, "the synthetic sample should contain duplicates"
    for name, clean in first.tables.items():
        assert sum(g.copies_removed for g in clean.duplicate_groups) == (
            clean.exact_duplicates_removed
        ), name

    # Independent recomputation from the raw frame: group record numbers by values.
    for table in ALL_TABLES:
        raw = synthetic_raw[table.name]
        by_values: dict[tuple[str, ...], list[int]] = {}
        for record in raw.itertuples(index=False):
            values = tuple(str(getattr(record, c)) for c in table.column_names)
            by_values.setdefault(values, []).append(int(record._0))
        expected = sorted(
            (
                (duplicate_row_hash(list(values)), numbers[0], tuple(numbers[1:]))
                for values, numbers in by_values.items()
                if len(numbers) > 1
            ),
            key=lambda item: item[1],
        )
        actual = [
            (g.row_hash, g.survivor_record_number, g.removed_record_numbers)
            for g in first.tables[table.name].duplicate_groups
        ]
        assert actual == expected, table.name
