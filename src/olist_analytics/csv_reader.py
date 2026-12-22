"""Robust reader for the original Olist CSV files.

Design goals:

* **Preserve source values exactly.** Every field is returned as the string
  that was in the file. Blanks stay ``""``; nothing is trimmed, typed or
  converted here.
* **Never crash on one bad record.** Records with the wrong number of fields,
  invalid UTF-8, NUL bytes or over-long values are *rejected* with their line
  number and reason. The rest of the file is still read.
* **Fail fast on file-level problems.** A missing file or a header that does
  not match the contract raises :class:`SourceContractError`.
* **Describe the file.** SHA-256, size, BOM, line terminators and the number
  of multi-line records are captured for the load audit and profiling.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from olist_analytics.schemas import SOURCE_ENCODING, ColumnType, TableSchema
from olist_analytics.source_files import SourceContractError, read_header

# Raw-layer VARCHAR size for every non-TEXT column. Real values are at most
# 46 characters; anything longer than this is treated as malformed.
RAW_VARCHAR_LENGTH = 255
# Rejected record text is truncated to keep the reject log bounded.
MAX_REJECT_TEXT = 2_000
_CHUNK = 1 << 20


@dataclass(frozen=True, slots=True)
class RejectedRecord:
    """A source record that could not be accepted into the raw layer."""

    record_number: int  # 1-based index among data records (header excluded)
    line_number: int  # 1-based physical line where the record starts
    reason: str
    raw_text: str


@dataclass(frozen=True, slots=True)
class FileFacts:
    """Byte-level facts about a source file."""

    sha256: str
    size_bytes: int
    has_bom: bool
    crlf_lines: int
    lf_lines: int

    @property
    def line_terminator(self) -> str:
        """``CRLF``, ``LF``, ``mixed`` or ``none``."""
        if self.crlf_lines and self.lf_lines:
            return "mixed"
        if self.crlf_lines:
            return "CRLF"
        if self.lf_lines:
            return "LF"
        return "none"


@dataclass(slots=True)
class SourceFileRead:
    """Result of reading one source file."""

    table: TableSchema
    path: Path
    facts: FileFacts
    header: tuple[str, ...]
    records: list[tuple[str, ...]] = field(default_factory=list)
    record_numbers: list[int] = field(default_factory=list)
    rejects: list[RejectedRecord] = field(default_factory=list)
    multiline_records: int = 0

    @property
    def records_read(self) -> int:
        """Accepted plus rejected data records."""
        return len(self.records) + len(self.rejects)


def file_facts(path: Path) -> FileFacts:
    """Hash the file and count its line terminators in one streaming pass."""
    digest = hashlib.sha256()
    size = 0
    crlf = 0
    newlines = 0
    previous_last = b""
    head = b""
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            if not head:
                head = chunk[:3]
            digest.update(chunk)
            size += len(chunk)
            newlines += chunk.count(b"\n")
            crlf += chunk.count(b"\r\n")
            if previous_last == b"\r" and chunk.startswith(b"\n"):
                crlf += 1  # CRLF split across two chunks
            previous_last = chunk[-1:]
    return FileFacts(
        sha256=digest.hexdigest(),
        size_bytes=size,
        has_bom=head == b"\xef\xbb\xbf",
        crlf_lines=crlf,
        lf_lines=newlines - crlf,
    )


def _to_csv_text(row: list[str]) -> str:
    """Re-serialise a parsed row for the reject log (for traceability)."""
    text = ",".join('"' + v.replace('"', '""') + '"' for v in row)
    return text[:MAX_REJECT_TEXT]


def _validate_row(row: list[str], table: TableSchema) -> str | None:
    """Return a rejection reason, or None if the row can be loaded."""
    expected = len(table.columns)
    if len(row) != expected:
        return f"expected {expected} fields, found {len(row)}"
    for value, column in zip(row, table.columns, strict=True):
        if any(0xDC80 <= ord(ch) <= 0xDCFF for ch in value):
            return f"invalid UTF-8 bytes in column {column.name}"
        if column.type is not ColumnType.TEXT and len(value) > RAW_VARCHAR_LENGTH:
            return f"value in column {column.name} longer than {RAW_VARCHAR_LENGTH} characters"
    return None


def read_source_file(path: Path, table: TableSchema) -> SourceFileRead:
    """Read and validate one Olist CSV file.

    Raises:
        SourceContractError: the file is missing or its header does not match
            the contract exactly (same names, same order).
    """
    if not path.is_file():
        raise SourceContractError(f"Source file not found: {path}")
    header = read_header(path)
    if header != table.column_names:
        missing = [c for c in table.column_names if c not in header]
        unexpected = [c for c in header if c not in table.column_names]
        raise SourceContractError(
            f"{path.name}: header does not match the contract for '{table.name}'. "
            f"missing={missing} unexpected={unexpected} "
            f"(expected order: {list(table.column_names)})"
        )

    result = SourceFileRead(table=table, path=path, facts=file_facts(path), header=header)
    # surrogateescape keeps undecodable bytes visible so a bad record can be
    # rejected on its own instead of aborting the whole file.
    with path.open("r", encoding=SOURCE_ENCODING, errors="surrogateescape", newline="") as handle:
        reader = csv.reader(handle, strict=False)
        next(reader)  # header, already validated
        record_number = 0
        while True:
            start_line = reader.line_num + 1
            try:
                row = next(reader)
            except StopIteration:
                break
            except csv.Error as exc:
                record_number += 1
                result.rejects.append(
                    RejectedRecord(record_number, start_line, f"CSV parse error: {exc}", "")
                )
                continue
            if not row:
                continue  # blank physical line: not a record
            record_number += 1
            if reader.line_num > start_line:
                result.multiline_records += 1
            reason = _validate_row(row, table)
            if reason is None:
                result.records.append(tuple(row))
                result.record_numbers.append(record_number)
            else:
                safe_text = _to_csv_text(row).encode("utf-8", "replace").decode("utf-8")
                result.rejects.append(RejectedRecord(record_number, start_line, reason, safe_text))
    return result
