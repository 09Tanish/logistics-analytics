"""Tests for the validating CSV reader used by profiling and ingestion."""

from __future__ import annotations

from pathlib import Path

import pytest

from olist_analytics.csv_reader import (
    RAW_VARCHAR_LENGTH,
    file_facts,
    read_source_file,
)
from olist_analytics.schemas import ALL_TABLES, TableSchema, get_table
from olist_analytics.source_files import SourceContractError

SELLERS = get_table("sellers")
REVIEWS = get_table("order_reviews")
SELLER_HEADER = ",".join(SELLERS.column_names)
SELLER_ID = "3442f8959a84dea7ee197c632cb2df15"


def _write(tmp_path: Path, content: bytes, name: str = "sellers.csv") -> Path:
    path = tmp_path / name
    path.write_bytes(content)
    return path


def test_reads_valid_records_and_preserves_leading_zeros(tmp_path: Path) -> None:
    path = _write(tmp_path, f"{SELLER_HEADER}\n{SELLER_ID},01234,campinas,SP\n".encode())
    result = read_source_file(path, SELLERS)
    assert result.records == [(SELLER_ID, "01234", "campinas", "SP")]
    assert result.record_numbers == [1]
    assert result.rejects == []
    assert result.records_read == 1


def test_wrong_field_count_is_rejected_not_fatal(tmp_path: Path) -> None:
    content = f"{SELLER_HEADER}\n{SELLER_ID},01234,campinas\n{SELLER_ID},01234,campinas,SP\n"
    result = read_source_file(_write(tmp_path, content.encode()), SELLERS)
    assert len(result.records) == 1
    assert result.record_numbers == [2]
    [reject] = result.rejects
    assert reject.record_number == 1
    assert reject.line_number == 2
    assert reject.reason == "expected 4 fields, found 3"
    assert SELLER_ID in reject.raw_text


def test_invalid_utf8_is_rejected_per_record(tmp_path: Path) -> None:
    content = (
        f"{SELLER_HEADER}\n".encode()
        + f"{SELLER_ID},01234,s\xe3o paulo,SP\n".encode("latin-1")
        + f"{SELLER_ID},01234,campinas,SP\n".encode()
    )
    result = read_source_file(_write(tmp_path, content), SELLERS)
    assert [r.reason for r in result.rejects] == ["invalid UTF-8 bytes in column seller_city"]
    assert len(result.records) == 1


def test_overlong_value_is_rejected(tmp_path: Path) -> None:
    long_city = "x" * (RAW_VARCHAR_LENGTH + 1)
    content = f"{SELLER_HEADER}\n{SELLER_ID},01234,{long_city},SP\n"
    result = read_source_file(_write(tmp_path, content.encode()), SELLERS)
    assert result.records == []
    assert "longer than 255" in result.rejects[0].reason


def test_multiline_quoted_text_and_crlf(tmp_path: Path) -> None:
    header = ",".join(REVIEWS.column_names)
    row = (
        '"a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4","b1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4",5,,'
        '"line one\r\nline two","2018-01-01 00:00:00","2018-01-02 10:00:00"'
    )
    content = f"{header}\r\n{row}\r\n".encode()
    result = read_source_file(_write(tmp_path, content, "reviews.csv"), REVIEWS)
    assert result.multiline_records == 1
    assert result.records[0][4] == "line one\r\nline two"
    assert result.facts.line_terminator == "CRLF"
    assert result.facts.crlf_lines == 3


def test_header_mismatch_raises_contract_error(tmp_path: Path) -> None:
    content = "seller_id,zip,seller_city,seller_state\n"
    with pytest.raises(SourceContractError, match="missing=\\['seller_zip_code_prefix'\\]"):
        read_source_file(_write(tmp_path, content.encode()), SELLERS)


def test_missing_file_raises_contract_error(tmp_path: Path) -> None:
    with pytest.raises(SourceContractError, match="not found"):
        read_source_file(tmp_path / "absent.csv", SELLERS)


def test_utf8_bom_is_detected_and_header_still_matches(tmp_path: Path) -> None:
    content = b"\xef\xbb\xbf" + f"{SELLER_HEADER}\n{SELLER_ID},01234,campinas,SP\n".encode()
    result = read_source_file(_write(tmp_path, content), SELLERS)
    assert result.facts.has_bom
    assert len(result.records) == 1


def test_blank_lines_are_not_records(tmp_path: Path) -> None:
    content = f"{SELLER_HEADER}\n\n{SELLER_ID},01234,campinas,SP\n\n"
    result = read_source_file(_write(tmp_path, content.encode()), SELLERS)
    assert result.records_read == 1


def test_file_facts_hash_and_terminators(tmp_path: Path) -> None:
    path = _write(tmp_path, b"a\r\nb\nc\r\n")
    facts = file_facts(path)
    assert facts.size_bytes == 8
    assert facts.crlf_lines == 2
    assert facts.lf_lines == 1
    assert facts.line_terminator == "mixed"
    assert len(facts.sha256) == 64
    assert file_facts(_write(tmp_path, b"", "empty.csv")).line_terminator == "none"


@pytest.mark.parametrize("table", ALL_TABLES, ids=lambda t: t.name)
def test_every_synthetic_file_reads_without_rejects(sample_dir: Path, table: TableSchema) -> None:
    result = read_source_file(sample_dir / table.file_name, table)
    assert result.rejects == []
    assert len(result.records) > 0
