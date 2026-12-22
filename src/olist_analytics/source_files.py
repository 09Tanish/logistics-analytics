"""Locate Olist CSV files and verify their headers against the contract.

This is a cheap pre-flight check that runs before any heavy ingestion. It only
reads the header line of each file, so it is safe on the full 1M-row files.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from olist_analytics.schemas import ALL_TABLES, SOURCE_ENCODING, TableSchema


class SourceContractError(RuntimeError):
    """Raised when source files are missing or do not match the contract."""


@dataclass(frozen=True, slots=True)
class FileCheck:
    """Result of checking one source file against its contract."""

    table: TableSchema
    path: Path
    exists: bool
    header: tuple[str, ...] = ()

    @property
    def missing_columns(self) -> tuple[str, ...]:
        return tuple(c for c in self.table.column_names if c not in self.header)

    @property
    def unexpected_columns(self) -> tuple[str, ...]:
        return tuple(c for c in self.header if c not in self.table.column_names)

    @property
    def order_matches(self) -> bool:
        return self.header == self.table.column_names

    @property
    def ok(self) -> bool:
        return self.exists and self.order_matches

    def describe(self) -> str:
        if not self.exists:
            return f"[MISSING] {self.table.file_name}"
        if self.ok:
            return f"[OK]      {self.table.file_name} ({len(self.header)} columns)"
        parts = []
        if self.missing_columns:
            parts.append(f"missing={list(self.missing_columns)}")
        if self.unexpected_columns:
            parts.append(f"unexpected={list(self.unexpected_columns)}")
        if not parts:
            parts.append("column order differs")
        return f"[INVALID] {self.table.file_name}: " + "; ".join(parts)


def read_header(path: Path) -> tuple[str, ...]:
    """Read the CSV header row, tolerating a UTF-8 BOM and any line ending.

    Decoding uses ``surrogateescape`` because the text layer decodes a whole
    buffer, not just the first line: a bad byte in a *data* record must not
    abort the header check (the record is rejected later, on its own). Bad
    bytes inside the header itself still fail the contract comparison.
    """
    with path.open("r", encoding=SOURCE_ENCODING, errors="surrogateescape", newline="") as handle:
        try:
            row = next(csv.reader(handle))
        except StopIteration:
            return ()
    return tuple(name.strip() for name in row)


def check_source_dir(
    directory: Path, tables: Iterable[TableSchema] = ALL_TABLES
) -> list[FileCheck]:
    """Check every expected Olist file in ``directory``."""
    results: list[FileCheck] = []
    for table in tables:
        path = directory / table.file_name
        if path.is_file():
            results.append(FileCheck(table, path, True, read_header(path)))
        else:
            results.append(FileCheck(table, path, False))
    return results


def assert_source_dir(directory: Path, tables: Iterable[TableSchema] = ALL_TABLES) -> None:
    """Raise :class:`SourceContractError` unless every file exists and matches."""
    if not directory.is_dir():
        raise SourceContractError(f"Data directory does not exist: {directory}")
    failures = [r for r in check_source_dir(directory, tables) if not r.ok]
    if failures:
        details = "\n".join(f"  {r.describe()}" for r in failures)
        raise SourceContractError(f"Source files in {directory} failed the contract:\n{details}")


def main(argv: list[str] | None = None) -> int:
    """CLI: ``olist-check-sources [DIR]`` (defaults to OLIST_RAW_DATA_DIR)."""
    parser = argparse.ArgumentParser(description="Verify Olist CSV headers against the contract.")
    parser.add_argument("directory", nargs="?", type=Path, help="Folder with the CSV files.")
    args = parser.parse_args(argv)

    directory: Path = args.directory
    if directory is None:
        from olist_analytics.config import ConfigError, load_settings

        try:
            directory = load_settings().raw_data_dir
        except ConfigError as exc:
            print(f"Configuration error: {exc}", file=sys.stderr)
            return 2

    if not directory.is_dir():
        print(f"Directory not found: {directory}", file=sys.stderr)
        return 2
    results = check_source_dir(directory)
    print(f"Checking {directory}")
    for result in results:
        print(f"  {result.describe()}")
    failed = sum(not r.ok for r in results)
    print(f"{len(results) - failed}/{len(results)} files match the contract.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
