"""Tests for source-file discovery and header validation."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from olist_analytics.schemas import ORDERS, PRODUCTS
from olist_analytics.source_files import (
    SourceContractError,
    assert_source_dir,
    check_source_dir,
    main,
    read_header,
)


@pytest.fixture
def sample_copy(tmp_path: Path, sample_dir: Path) -> Path:
    target = tmp_path / "sample"
    shutil.copytree(sample_dir, target)
    return target


def test_committed_sample_passes_the_contract(sample_dir: Path) -> None:
    assert_source_dir(sample_dir)
    assert all(r.ok for r in check_source_dir(sample_dir))


def test_read_header_strips_utf8_bom(tmp_path: Path) -> None:
    path = tmp_path / "bom.csv"
    path.write_bytes(b"\xef\xbb\xbfa,b\r\n1,2\r\n")
    assert read_header(path) == ("a", "b")


def test_read_header_of_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.csv"
    path.write_bytes(b"")
    assert read_header(path) == ()


def test_missing_file_is_reported(sample_copy: Path) -> None:
    (sample_copy / ORDERS.file_name).unlink()
    results = {r.table.name: r for r in check_source_dir(sample_copy)}
    assert not results["orders"].exists
    assert "[MISSING]" in results["orders"].describe()
    with pytest.raises(SourceContractError, match=ORDERS.file_name):
        assert_source_dir(sample_copy)


def test_renamed_column_is_reported(sample_copy: Path) -> None:
    path = sample_copy / PRODUCTS.file_name
    data = path.read_bytes().replace(b"product_name_lenght", b"product_name_length", 1)
    path.write_bytes(data)
    result = next(r for r in check_source_dir(sample_copy) if r.table is PRODUCTS)
    assert result.missing_columns == ("product_name_lenght",)
    assert result.unexpected_columns == ("product_name_length",)
    assert not result.ok


def test_reordered_columns_fail(tmp_path: Path) -> None:
    path = tmp_path / ORDERS.file_name
    path.write_text(",".join(reversed(ORDERS.column_names)) + "\n", encoding="utf-8")
    result = next(r for r in check_source_dir(tmp_path) if r.table is ORDERS)
    assert not result.missing_columns and not result.unexpected_columns
    assert not result.ok
    assert "column order differs" in result.describe()


def test_missing_directory_raises(tmp_path: Path) -> None:
    with pytest.raises(SourceContractError, match="does not exist"):
        assert_source_dir(tmp_path / "nope")


def test_cli_exit_codes(sample_copy: Path, tmp_path: Path) -> None:
    assert main([str(sample_copy)]) == 0
    (sample_copy / ORDERS.file_name).unlink()
    assert main([str(sample_copy)]) == 1
    assert main([str(tmp_path / "nope")]) == 2
