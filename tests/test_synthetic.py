"""Tests for the deterministic synthetic sample generator."""

from __future__ import annotations

import io
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from olist_analytics.schemas import (
    ALL_TABLES,
    CATEGORY_TRANSLATION,
    DATETIME_FORMAT,
    ORDER_REVIEWS,
    ORDER_STATUSES,
    PAYMENT_TYPES,
    SOURCE_ENCODING,
    ColumnType,
    TableSchema,
)
from olist_analytics.synthetic import (
    MANIFEST_NAME,
    SampleFile,
    build_manifest,
    manifest_bytes,
    render_sample,
    write_sample,
)

Tables = dict[str, list[dict[str, str]]]


# ------------------------------------------------------------ determinism
def test_generation_is_deterministic(rendered_sample: list[SampleFile]) -> None:
    again = render_sample()
    assert [(f.name, f.content) for f in again] == [(f.name, f.content) for f in rendered_sample]


def test_different_seed_gives_different_data(rendered_sample: list[SampleFile]) -> None:
    other = {f.name: f.content for f in render_sample(seed=7)}
    assert any(other[f.name] != f.content for f in rendered_sample)


def test_committed_sample_matches_generator(
    sample_dir: Path, rendered_sample: list[SampleFile]
) -> None:
    """Guards against hand-edits and stale samples. Regenerate with olist-generate-sample."""
    for sample in rendered_sample:
        assert (sample_dir / sample.name).read_bytes() == sample.content, sample.name
    expected = manifest_bytes(build_manifest(rendered_sample, seed=42))
    assert (sample_dir / MANIFEST_NAME).read_bytes() == expected


def test_write_sample_round_trip(tmp_path: Path) -> None:
    files = write_sample(tmp_path, seed=3)
    manifest = json.loads((tmp_path / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["synthetic"] is True
    assert "SYNTHETIC" in manifest["warning"]
    assert set(manifest["files"]) == {f.name for f in files}
    for sample in files:
        assert manifest["files"][sample.name]["sha256"] == sample.sha256


def test_sample_is_clearly_labelled_synthetic(sample_dir: Path) -> None:
    manifest = json.loads((sample_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["synthetic"] is True
    readme = (sample_dir / "README.md").read_text(encoding="utf-8")
    assert "SYNTHETIC" in readme


# ------------------------------------------------------------ byte format
def test_byte_format_matches_original_files(rendered_sample: list[SampleFile]) -> None:
    by_name = {f.name: f.content for f in rendered_sample}
    for schema in ALL_TABLES:
        content = by_name[schema.file_name]
        assert content.startswith(b"\xef\xbb\xbf") == schema.has_bom, schema.name
        first_line_end = content.index(b"\n")
        crlf = content[first_line_end - 1 : first_line_end] == b"\r"
        assert crlf == (schema.line_terminator == "\r\n"), schema.name


# ------------------------------------------------------------ integrity
def test_primary_keys_are_unique(sample_tables: Tables) -> None:
    for schema in ALL_TABLES:
        if not schema.primary_key:
            continue
        keys = [tuple(r[c] for c in schema.primary_key) for r in sample_tables[schema.name]]
        assert len(keys) == len(set(keys)), schema.name


def test_enforced_foreign_keys_hold(sample_tables: Tables) -> None:
    for schema in ALL_TABLES:
        for fk in schema.foreign_keys:
            if not fk.enforced:
                continue
            parent = {tuple(r[c] for c in fk.ref_columns) for r in sample_tables[fk.ref_table]}
            for row in sample_tables[schema.name]:
                assert tuple(row[c] for c in fk.columns) in parent, (schema.name, fk)


def test_non_nullable_columns_are_populated(sample_tables: Tables) -> None:
    for schema in ALL_TABLES:
        required = [c.name for c in schema.columns if not c.nullable]
        for row in sample_tables[schema.name]:
            for column in required:
                assert row[column] != "", (schema.name, column)


def test_values_parse_as_their_logical_types(sample_tables: Tables) -> None:
    for schema in ALL_TABLES:
        for column in schema.columns:
            for row in sample_tables[schema.name]:
                value = row[column.name]
                if value == "":
                    continue
                if column.type is ColumnType.DATETIME:
                    datetime.strptime(value, DATETIME_FORMAT)
                elif column.type is ColumnType.INTEGER:
                    int(value)
                elif column.type in (ColumnType.DECIMAL, ColumnType.FLOAT):
                    float(value)
                elif column.type is ColumnType.ID:
                    assert len(value) == 32 and int(value, 16) >= 0
                elif column.type is ColumnType.ZIP_PREFIX:
                    assert len(value) == 5 and value.isdigit()
                elif column.type is ColumnType.STATE:
                    assert len(value) == 2 and value.isupper()
                if column.max_length is not None and column.type is not ColumnType.TEXT:
                    assert len(value) <= column.max_length, (schema.name, column.name)


def test_enumerations_use_known_values(sample_tables: Tables) -> None:
    assert {r["order_status"] for r in sample_tables["orders"]} <= set(ORDER_STATUSES)
    assert {r["payment_type"] for r in sample_tables["order_payments"]} <= set(PAYMENT_TYPES)
    assert {r["review_score"] for r in sample_tables["order_reviews"]} <= set("12345")


def test_order_timestamps_are_chronological(sample_tables: Tables) -> None:
    def ts(value: str) -> datetime | None:
        return datetime.strptime(value, DATETIME_FORMAT) if value else None

    for row in sample_tables["orders"]:
        chain = [
            ts(row["order_purchase_timestamp"]),
            ts(row["order_approved_at"]),
            ts(row["order_delivered_carrier_date"]),
            ts(row["order_delivered_customer_date"]),
        ]
        present = [t for t in chain if t is not None]
        assert present == sorted(present), row["order_id"]


def test_payments_match_item_totals(sample_tables: Tables) -> None:
    item_totals: Counter[str] = Counter()
    for row in sample_tables["order_items"]:
        cents = round(float(row["price"]) * 100) + round(float(row["freight_value"]) * 100)
        item_totals[row["order_id"]] += cents
    paid: Counter[str] = Counter()
    not_defined: set[str] = set()
    for row in sample_tables["order_payments"]:
        paid[row["order_id"]] += round(float(row["payment_value"]) * 100)
        if row["payment_type"] == "not_defined":
            not_defined.add(row["order_id"])
    for order_id, total in item_totals.items():
        if order_id not in not_defined:
            assert paid[order_id] == total, order_id


# ------------------------------------------------------------ source quirks
def test_reproduces_known_source_quirks(sample_tables: Tables) -> None:
    orders = sample_tables["orders"]
    customers = sample_tables["customers"]
    products = sample_tables["products"]
    reviews = sample_tables["order_reviews"]
    geo_zips = {r["geolocation_zip_code_prefix"] for r in sample_tables["geolocation"]}
    translated = {r["product_category_name"] for r in sample_tables["category_translation"]}

    # Leading-zero zip prefixes (lost if read as integers).
    assert any(r["customer_zip_code_prefix"].startswith("0") for r in customers)
    # Repeat customers: several customer_id per customer_unique_id.
    assert len({r["customer_unique_id"] for r in customers}) < len(customers)
    # NULL lifecycle timestamps.
    assert any(r["order_delivered_customer_date"] == "" for r in orders)
    assert any(r["order_approved_at"] == "" for r in orders)
    # Products with blank category / dimensions, and an untranslated category.
    assert any(r["product_category_name"] == "" for r in products)
    assert any(r["product_weight_g"] == "" for r in products)
    categories = {r["product_category_name"] for r in products} - {""}
    assert categories - translated
    # Customer zips missing from geolocation; duplicate geolocation rows.
    assert {r["customer_zip_code_prefix"] for r in customers} - geo_zips
    geo_rows = [tuple(r.values()) for r in sample_tables["geolocation"]]
    assert len(set(geo_rows)) < len(geo_rows)
    # Multi-item orders, split payments.
    assert any(r["order_item_id"] != "1" for r in sample_tables["order_items"])
    assert any(r["payment_sequential"] != "1" for r in sample_tables["order_payments"])
    # review_id duplicated across orders; an order with two reviews; multi-line comments.
    assert len({r["review_id"] for r in reviews}) < len(reviews)
    assert len({r["order_id"] for r in reviews}) < len(reviews)
    assert any("\n" in r["review_comment_message"] for r in reviews)


# ------------------------------------------------------------ pandas compatibility
@pytest.mark.parametrize("schema", ALL_TABLES, ids=lambda s: s.name)
def test_pandas_reads_every_file_with_string_dtypes(
    schema: TableSchema, rendered_sample: list[SampleFile], sample_tables: Tables
) -> None:
    content = next(f.content for f in rendered_sample if f.name == schema.file_name)
    zip_cols = schema.columns_of_type(ColumnType.ZIP_PREFIX)
    frame = pd.read_csv(
        io.BytesIO(content),
        encoding=SOURCE_ENCODING,
        dtype=dict.fromkeys(zip_cols, str),
    )
    assert tuple(frame.columns) == schema.column_names
    assert len(frame) == len(sample_tables[schema.name])
    for column in zip_cols:
        assert frame[column].str.len().eq(5).all()


def test_translation_file_has_no_bom_in_column_name(rendered_sample: list[SampleFile]) -> None:
    content = next(f.content for f in rendered_sample if f.name == CATEGORY_TRANSLATION.file_name)
    frame = pd.read_csv(io.BytesIO(content), encoding=SOURCE_ENCODING)
    assert frame.columns[0] == "product_category_name"


def test_multiline_reviews_survive_pandas(rendered_sample: list[SampleFile]) -> None:
    content = next(f.content for f in rendered_sample if f.name == ORDER_REVIEWS.file_name)
    frame = pd.read_csv(io.BytesIO(content), encoding=SOURCE_ENCODING)
    messages = frame["review_comment_message"].dropna()
    assert messages.str.contains("\n").any()
    assert not messages.str.contains("\r").any()
