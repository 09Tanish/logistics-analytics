"""Tests for the Olist source-file contract."""

from __future__ import annotations

import pytest

from olist_analytics.schemas import (
    ALL_TABLES,
    ORDER_REVIEWS,
    PRODUCTS,
    TABLES_BY_FILE,
    ColumnType,
    get_table,
)

EXPECTED_FILES = {
    "olist_customers_dataset.csv",
    "olist_geolocation_dataset.csv",
    "olist_order_items_dataset.csv",
    "olist_order_payments_dataset.csv",
    "olist_order_reviews_dataset.csv",
    "olist_orders_dataset.csv",
    "olist_products_dataset.csv",
    "olist_sellers_dataset.csv",
    "product_category_name_translation.csv",
}


def test_all_nine_original_files_are_covered() -> None:
    assert set(TABLES_BY_FILE) == EXPECTED_FILES
    assert len(ALL_TABLES) == 9


def test_table_and_column_names_are_unique() -> None:
    assert len({t.name for t in ALL_TABLES}) == len(ALL_TABLES)
    for table in ALL_TABLES:
        assert len(set(table.column_names)) == len(table.column_names), table.name


def test_primary_keys_reference_existing_columns() -> None:
    for table in ALL_TABLES:
        for column in table.primary_key:
            table.column(column)  # raises KeyError if absent


def test_primary_key_columns_are_not_nullable() -> None:
    for table in ALL_TABLES:
        for column in table.primary_key:
            assert not table.column(column).nullable, (table.name, column)


def test_foreign_keys_reference_existing_tables_and_columns() -> None:
    for table in ALL_TABLES:
        for fk in table.foreign_keys:
            ref = get_table(fk.ref_table)
            assert len(fk.columns) == len(fk.ref_columns)
            for column in fk.columns:
                table.column(column)
            for column in fk.ref_columns:
                ref.column(column)


def test_tables_are_ordered_parents_first() -> None:
    position = {t.name: i for i, t in enumerate(ALL_TABLES)}
    for table in ALL_TABLES:
        for fk in table.foreign_keys:
            assert position[fk.ref_table] < position[table.name], (table.name, fk.ref_table)


def test_source_typos_are_preserved() -> None:
    # The pipeline must accept the original files exactly as published.
    assert "product_name_lenght" in PRODUCTS.column_names
    assert "product_description_lenght" in PRODUCTS.column_names


def test_reviews_key_is_composite() -> None:
    # review_id alone is duplicated in the original data.
    assert ORDER_REVIEWS.primary_key == ("review_id", "order_id")


def test_zip_prefixes_are_typed_as_strings_to_keep_leading_zeros() -> None:
    zip_columns = [
        (t.name, c.name) for t in ALL_TABLES for c in t.columns if "zip_code_prefix" in c.name
    ]
    assert len(zip_columns) == 3
    for table_name, column_name in zip_columns:
        assert get_table(table_name).column(column_name).type is ColumnType.ZIP_PREFIX


def test_get_table_unknown_name() -> None:
    with pytest.raises(KeyError, match="Unknown Olist table"):
        get_table("does_not_exist")
