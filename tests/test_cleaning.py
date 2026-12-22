"""Tests for the pure-pandas cleaning rules (no database needed)."""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from olist_analytics.cleaning import (
    RULES,
    SPECS,
    aggregate_zip_locations,
    build_staging,
    clean_table,
    normalize_place_name,
    parse_decimal,
    raw_frame,
)
from olist_analytics.csv_reader import read_source_file
from olist_analytics.schemas import ALL_TABLES, get_table

ID_A = "a" * 32
ID_B = "b" * 32
ID_C = "c" * 32

RowFactory = Callable[..., dict[str, str]]


def _frame(table_name: str, rows: list[dict[str, str]]) -> pd.DataFrame:
    table = get_table(table_name)
    records = [tuple(row[c] for c in table.column_names) for row in rows]
    return raw_frame(table, range(1, len(rows) + 1), records)


def _order(**overrides: str) -> dict[str, str]:
    row = {
        "order_id": ID_A,
        "customer_id": ID_B,
        "order_status": "delivered",
        "order_purchase_timestamp": "2018-01-01 10:00:00",
        "order_approved_at": "2018-01-01 11:00:00",
        "order_delivered_carrier_date": "2018-01-02 10:00:00",
        "order_delivered_customer_date": "2018-01-05 10:00:00",
        "order_estimated_delivery_date": "2018-01-10 00:00:00",
    }
    row.update(overrides)
    return row


def _clean_orders(*rows: dict[str, str]) -> tuple[pd.DataFrame, dict[str, int], list[str]]:
    result = clean_table(_frame("orders", list(rows)), "orders")
    return result.frame, result.audit, [q.rule_id for q in result.quarantine]


@pytest.fixture(scope="module")
def synthetic_raw(sample_dir: Path) -> dict[str, pd.DataFrame]:
    frames = {}
    for table in ALL_TABLES:
        read = read_source_file(sample_dir / table.file_name, table)
        frames[table.name] = raw_frame(table, read.record_numbers, read.records)
    return frames


# ---------------------------------------------------------------- helpers
@pytest.mark.parametrize(
    ("value", "expected"),
    [("São  Paulo", "sao paulo"), (" RIBEIRÃO preto ", "ribeirao preto"), ("", "")],
)
def test_normalize_place_name(value: str, expected: str) -> None:
    assert normalize_place_name(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("10", Decimal("10")),
        ("10.5", Decimal("10.5")),
        ("0.01", Decimal("0.01")),
        ("1.234", None),
        ("-1", None),
        ("1,5", None),
        ("abc", None),
    ],
)
def test_parse_decimal(value: str, expected: Decimal | None) -> None:
    assert parse_decimal(value) == expected


def test_every_rule_used_in_code_is_documented() -> None:
    source = (Path(__file__).parents[1] / "src/olist_analytics/cleaning.py").read_text("utf-8")
    for rule_id in RULES:
        assert f'"{rule_id}"' in source.split("RULES: dict[str, str] = {", 1)[1]
    assert len(RULES) == len(set(RULES))


# ---------------------------------------------------------------- single-table rules
def test_valid_order_passes_with_types_converted() -> None:
    frame, audit, quarantined = _clean_orders(_order())
    assert quarantined == []
    assert audit == {}
    row = frame.iloc[0]
    assert row["order_purchase_timestamp"] == pd.Timestamp("2018-01-01 10:00:00")
    assert row["order_estimated_delivery_date"] == pd.Timestamp("2018-01-10")
    assert int(row["_record_number"]) == 1


def test_exact_duplicates_are_counted_not_quarantined() -> None:
    result = clean_table(_frame("orders", [_order(), _order()]), "orders")
    assert result.exact_duplicates_removed == 1
    assert result.audit["EXACT_DUPLICATE_REMOVED"] == 1
    assert len(result.frame) == 1
    assert result.quarantine == []


def test_duplicate_key_with_different_values_is_quarantined_with_raw_values() -> None:
    result = clean_table(_frame("orders", [_order(), _order(order_status="shipped")]), "orders")
    assert len(result.frame) == 1
    [record] = result.quarantine
    assert record.rule_id == "DUPLICATE_KEY"
    assert record.record_number == 2
    assert json.loads(record.record_json)["order_status"] == "shipped"


def test_whitespace_case_and_blank_handling() -> None:
    frame, audit, _ = _clean_orders(
        _order(order_id=f"  {ID_A.upper()} ", order_status=" Delivered", order_approved_at=" ")
    )
    assert frame.iloc[0]["order_id"] == ID_A
    assert frame.iloc[0]["order_status"] == "delivered"
    assert pd.isna(frame.iloc[0]["order_approved_at"])
    assert audit["WHITESPACE_TRIMMED"] == 3
    assert audit["ID_LOWERCASED"] == 1
    assert audit["TEXT_STANDARDISED"] == 1
    assert audit["BLANK_TO_NULL"] == 1


@pytest.mark.parametrize(
    ("overrides", "rule"),
    [
        ({"order_purchase_timestamp": ""}, "MISSING_REQUIRED_VALUE"),
        ({"order_id": "not-an-id"}, "INVALID_REQUIRED_VALUE"),
        ({"order_purchase_timestamp": "01/02/2018"}, "INVALID_REQUIRED_VALUE"),
    ],
)
def test_required_value_problems_are_quarantined(overrides: dict[str, str], rule: str) -> None:
    frame, audit, quarantined = _clean_orders(_order(**overrides), _order(order_id=ID_C))
    assert quarantined == [rule]
    assert audit[rule] == 1
    assert list(frame["order_id"]) == [ID_C]


def test_invalid_optional_value_is_set_null_with_issue() -> None:
    result = clean_table(_frame("orders", [_order(order_approved_at="yesterday")]), "orders")
    assert pd.isna(result.frame.iloc[0]["order_approved_at"])
    [issue] = result.issues
    assert (issue.rule_id, issue.column, issue.observed_value) == (
        "INVALID_VALUE_SET_NULL",
        "order_approved_at",
        "yesterday",
    )


def test_date_only_column_drops_time_with_issue() -> None:
    result = clean_table(
        _frame("orders", [_order(order_estimated_delivery_date="2018-01-10 13:45:00")]), "orders"
    )
    assert result.frame.iloc[0]["order_estimated_delivery_date"] == pd.Timestamp("2018-01-10")
    assert result.audit["DATE_HAS_TIME_COMPONENT"] == 1


def test_timestamp_sequence_and_status_mismatch_are_flagged_but_kept() -> None:
    result = clean_table(
        _frame(
            "orders",
            [
                _order(order_delivered_customer_date="2017-12-31 00:00:00"),
                _order(order_id=ID_C, order_delivered_customer_date=""),
            ],
        ),
        "orders",
    )
    assert len(result.frame) == 2
    assert result.audit["ORDER_TIMESTAMP_SEQUENCE"] == 2  # before purchase and before carrier
    assert result.audit["ORDER_STATUS_DATE_MISMATCH"] == 1


def test_unexpected_status_is_kept_with_warning() -> None:
    result = clean_table(_frame("orders", [_order(order_status="lost")]), "orders")
    assert result.frame.iloc[0]["order_status"] == "lost"
    assert result.audit["UNEXPECTED_VALUE"] == 1


def test_zip_codes_are_padded_and_state_uppercased() -> None:
    row = {
        "customer_id": ID_A,
        "customer_unique_id": ID_B,
        "customer_zip_code_prefix": "1037",
        "customer_city": "São Paulo",
        "customer_state": "sp",
    }
    result = clean_table(_frame("customers", [row]), "customers")
    out = result.frame.iloc[0]
    assert out["customer_zip_code_prefix"] == "01037"
    assert out["customer_city"] == "sao paulo"
    assert out["customer_state"] == "SP"
    assert result.audit["ZIP_ZERO_PADDED"] == 1
    assert result.audit["STATE_UPPERCASED"] == 1


def test_invalid_state_and_zip_become_null() -> None:
    row = {
        "customer_id": ID_A,
        "customer_unique_id": ID_B,
        "customer_zip_code_prefix": "12-34",
        "customer_city": "x",
        "customer_state": "XX",
    }
    result = clean_table(_frame("customers", [row]), "customers")
    assert result.frame.iloc[0][["customer_zip_code_prefix", "customer_state"]].isna().all()
    assert result.audit["INVALID_VALUE_SET_NULL"] == 2


def _review(**overrides: str) -> dict[str, str]:
    row = {
        "review_id": ID_A,
        "order_id": ID_B,
        "review_score": "5",
        "review_comment_title": "",
        "review_comment_message": "muito bom\r\nrecomendo",
        "review_creation_date": "2018-01-10 00:00:00",
        "review_answer_timestamp": "2018-01-11 08:00:00",
    }
    row.update(overrides)
    return row


def test_review_rules() -> None:
    result = clean_table(
        _frame(
            "order_reviews",
            [
                _review(),
                _review(order_id=ID_C),  # same review_id, other order: kept
                _review(review_id=ID_C, review_score="6"),  # out of range: quarantined
                _review(review_id=ID_B, review_answer_timestamp="2018-01-09 00:00:00"),
            ],
        ),
        "order_reviews",
    )
    assert len(result.frame) == 3
    assert list(result.frame["review_id"]).count(ID_A) == 2
    assert [q.rule_id for q in result.quarantine] == ["INVALID_REQUIRED_VALUE"]
    assert result.frame.iloc[0]["review_comment_message"] == "muito bom\nrecomendo"
    assert result.audit["LINE_BREAKS_NORMALISED"] == 4  # counted before quarantine
    assert result.audit["REVIEW_ANSWERED_BEFORE_CREATION"] == 1


def test_payment_rules() -> None:
    rows = [
        {
            "order_id": ID_A,
            "payment_sequential": "1",
            "payment_type": "not_defined",
            "payment_installments": "0",
            "payment_value": "0.00",
        }
    ]
    result = clean_table(_frame("order_payments", rows), "order_payments")
    assert len(result.frame) == 1
    assert result.frame.iloc[0]["payment_value"] == Decimal("0.00")
    for rule in ("PAYMENT_ZERO_INSTALLMENTS", "PAYMENT_ZERO_VALUE", "PAYMENT_TYPE_NOT_DEFINED"):
        assert result.audit[rule] == 1


def test_products_are_renamed_and_missing_data_flagged() -> None:
    row = dict.fromkeys(get_table("products").column_names, "")
    row["product_id"] = ID_A
    row["product_weight_g"] = "abc"
    result = clean_table(_frame("products", [row]), "products")
    assert "product_name_length" in result.frame.columns
    assert "product_name_lenght" not in result.frame.columns
    assert result.audit["PRODUCT_CATEGORY_MISSING"] == 1
    assert result.audit["PRODUCT_DIMENSIONS_MISSING"] == 1
    assert result.audit["INVALID_VALUE_SET_NULL"] == 1


def test_geolocation_outside_brazil_is_flagged_and_excluded_from_zip_aggregate() -> None:
    rows = [
        {
            "geolocation_zip_code_prefix": "1037",
            "geolocation_lat": lat,
            "geolocation_lng": lng,
            "geolocation_city": city,
            "geolocation_state": "SP",
        }
        for lat, lng, city in [
            ("-23.5", "-46.6", "sao paulo"),
            ("-23.7", "-46.8", "são paulo"),
            ("-23.6", "-46.7", "osasco"),
            ("42.0", "-8.0", "sao paulo"),  # Portugal: outside Brazil
        ]
    ]
    result = clean_table(_frame("geolocation", rows), "geolocation")
    assert list(result.frame["is_within_brazil"]) == [1, 1, 1, 0]
    assert result.audit["COORDINATES_OUTSIDE_BRAZIL"] == 1
    zips = aggregate_zip_locations(result.frame)
    assert len(zips) == 1
    out = zips.iloc[0]
    assert out["zip_code_prefix"] == "01037"
    assert out["latitude"] == pytest.approx(-23.6)
    assert out["city"] == "sao paulo"  # 2 of 3 points inside Brazil
    assert out["sample_count"] == 3


def test_zip_aggregate_breaks_ties_alphabetically_and_handles_empty() -> None:
    frame = pd.DataFrame(
        {
            "geolocation_zip_code_prefix": ["00001", "00001"],
            "geolocation_lat": [-10.0, -12.0],
            "geolocation_lng": [-50.0, -52.0],
            "geolocation_city": ["zeta", "alfa"],
            "geolocation_state": ["GO", "GO"],
            "is_within_brazil": [1, 1],
        }
    )
    assert aggregate_zip_locations(frame).iloc[0]["city"] == "alfa"
    assert aggregate_zip_locations(frame.iloc[0:0]).empty


# ---------------------------------------------------------------- cross-table rules
def test_synthetic_build_reconciles_every_table(synthetic_raw: dict[str, pd.DataFrame]) -> None:
    build = build_staging(synthetic_raw)
    for name, table in build.tables.items():
        staged = int(table.frame["_record_number"].notna().sum())
        assert table.rows_in == len(synthetic_raw[name])
        assert table.rows_in == staged + table.exact_duplicates_removed + len(table.quarantine), (
            name
        )
    assert set(build.tables) == {t.name for t in ALL_TABLES}
    assert not build.zip_locations.empty


def test_orphans_are_quarantined(synthetic_raw: dict[str, pd.DataFrame]) -> None:
    raw = dict(synthetic_raw)
    items = raw["order_items"]
    orphan = items.iloc[[0]].copy()
    orphan["order_id"] = "f" * 32
    orphan["_record_number"] = int(items["_record_number"].max()) + 1
    raw["order_items"] = pd.concat([items, orphan], ignore_index=True)
    build = build_staging(raw)
    quarantined = build.tables["order_items"].quarantine
    assert [q.rule_id for q in quarantined] == ["ORPHAN_RECORD"]
    assert quarantined[0].record_number == orphan["_record_number"].iloc[0]
    assert "f" * 32 not in set(build.tables["order_items"].frame["order_id"])


def test_missing_category_translations_are_supplemented(
    synthetic_raw: dict[str, pd.DataFrame],
) -> None:
    raw = dict(synthetic_raw)
    products = raw["products"].copy()
    products.loc[0, "product_category_name"] = "pc_gamer"
    products.loc[1, "product_category_name"] = "categoria_nova"
    raw["products"] = products
    build = build_staging(raw)
    translation = build.tables["category_translation"]
    extra = translation.frame[translation.frame["is_supplemental"] == 1].set_index(
        "product_category_name"
    )["product_category_name_english"]
    assert extra.to_dict() == {"categoria_nova": "categoria_nova", "pc_gamer": "pc_gamer"}
    assert translation.audit["CATEGORY_TRANSLATION_SUPPLEMENTED"] == 1
    assert translation.audit["CATEGORY_UNTRANSLATED"] == 1
    products_out = build.tables["products"].frame
    gamer = products_out[products_out["product_category_name"] == "pc_gamer"]
    assert not gamer.empty
    assert set(gamer["product_category_name_english"]) == {"pc_gamer"}


def test_staging_specs_cover_every_table() -> None:
    assert set(SPECS) == {t.name for t in ALL_TABLES}
    for spec in SPECS.values():
        assert spec.required <= set(spec.table.column_names)
        assert spec.date_only <= set(spec.table.column_names)
