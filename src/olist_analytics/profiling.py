"""Profile the nine Olist CSV files (no database needed).

For every file the profile captures: byte format (size, SHA-256, BOM, line
endings, multi-line records, rejected records), row and column counts, and per
column the contract type, inferred type, missing values, distinct values,
length range, whitespace and case inconsistencies, values that do not parse
as the contract type, numeric distributions, date ranges and top values.
At table level it captures exact duplicate rows, primary-key validity,
single-column key candidates, foreign-key orphans and unexpected values.

The output (JSON + Markdown) contains no timestamps: profiling the same files
always produces byte-identical reports.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from olist_analytics.cleaning import ACCEPTED_VALUES, BR_STATES, parse_decimal
from olist_analytics.csv_reader import SourceFileRead, read_source_file
from olist_analytics.dataset_identity import DatasetIdentityError, identify_dataset
from olist_analytics.schemas import ALL_TABLES, DATETIME_FORMAT, ColumnType, TableSchema
from olist_analytics.source_files import SourceContractError

_TOP_VALUES_MAX_DISTINCT = 30
_PATTERNS: dict[str, str] = {
    "integer": r"\d+",
    "decimal": r"-?\d+\.\d+",
    "datetime": r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}",
    "hex32": r"[0-9a-f]{32}",
    "zip5": r"\d{5}",
}


def _round(value: float) -> float | None:
    return None if value is None or math.isnan(value) else round(float(value), 4)


def _infer_type(values: pd.Series) -> str:
    """Most specific pattern matched by every non-empty value."""
    if values.empty:
        return "empty"
    for name in ("hex32", "zip5", "integer", "decimal", "datetime"):
        if values.str.fullmatch(_PATTERNS[name]).all():
            return name
    if values.str.fullmatch(r"-?\d+(\.\d+)?").all():
        return "number"
    return "text"


def _invalid_for_contract(values: pd.Series, ctype: ColumnType, column: str) -> int:
    """Count non-empty values that would not parse as the contract type."""
    stripped = values.str.strip()
    if ctype is ColumnType.ID:
        return int((~stripped.str.fullmatch(_PATTERNS["hex32"])).sum())
    if ctype is ColumnType.ZIP_PREFIX:
        return int((~stripped.str.fullmatch(_PATTERNS["zip5"])).sum())
    if ctype is ColumnType.STATE:
        return int((~stripped.str.upper().isin(BR_STATES)).sum())
    if ctype is ColumnType.INTEGER:
        return int((~stripped.str.fullmatch(_PATTERNS["integer"])).sum())
    if ctype is ColumnType.DECIMAL:
        return int(stripped.map(lambda v: parse_decimal(v) is None).sum())
    if ctype is ColumnType.FLOAT:
        return int(pd.to_numeric(stripped, errors="coerce").isna().sum())
    if ctype is ColumnType.DATETIME:
        return int(pd.to_datetime(stripped, format=DATETIME_FORMAT, errors="coerce").isna().sum())
    return 0


def profile_column(series: pd.Series, table: TableSchema, column: str) -> dict[str, Any]:
    ctype = table.column(column).type
    total = len(series)
    non_empty = series[series != ""]
    missing = total - len(non_empty)
    lengths = non_empty.str.len()
    stripped = non_empty.str.strip()
    profile: dict[str, Any] = {
        "contract_type": ctype.value,
        "inferred_type": _infer_type(stripped[stripped != ""]),
        "nullable_in_contract": table.column(column).nullable,
        "missing": missing,
        "missing_pct": round(100 * missing / total, 4) if total else 0.0,
        "distinct": int(non_empty.nunique()),
        "min_length": int(lengths.min()) if len(lengths) else None,
        "max_length": int(lengths.max()) if len(lengths) else None,
        "leading_trailing_whitespace": int((stripped != non_empty).sum()),
        "invalid_for_contract_type": _invalid_for_contract(non_empty, ctype, column),
    }
    if ctype in (ColumnType.STRING, ColumnType.STATE):
        lowered = non_empty.str.lower()
        profile["values_with_uppercase"] = int((lowered != non_empty).sum())
        profile["values_with_non_ascii"] = int(non_empty.map(lambda v: not v.isascii()).sum())
    if ctype is ColumnType.TEXT:
        profile["values_with_line_breaks"] = int(non_empty.str.contains("\n|\r", regex=True).sum())
    if ctype in (ColumnType.INTEGER, ColumnType.DECIMAL, ColumnType.FLOAT):
        numbers = pd.to_numeric(non_empty, errors="coerce").dropna()
        if len(numbers):
            q = numbers.quantile([0.25, 0.5, 0.75])
            profile["distribution"] = {
                "min": _round(numbers.min()),
                "p25": _round(q.loc[0.25]),
                "median": _round(q.loc[0.5]),
                "p75": _round(q.loc[0.75]),
                "max": _round(numbers.max()),
                "mean": _round(numbers.mean()),
                "std": _round(numbers.std()),
                "zeros": int((numbers == 0).sum()),
                "negatives": int((numbers < 0).sum()),
            }
    if ctype is ColumnType.DATETIME:
        parsed = pd.to_datetime(non_empty, format=DATETIME_FORMAT, errors="coerce").dropna()
        if len(parsed):
            profile["date_range"] = {
                "min": parsed.min().strftime(DATETIME_FORMAT),
                "max": parsed.max().strftime(DATETIME_FORMAT),
                "midnight_only": bool((parsed == parsed.dt.normalize()).all()),
            }
    if 0 < profile["distinct"] <= _TOP_VALUES_MAX_DISTINCT and ctype is not ColumnType.ID:
        counts = non_empty.value_counts()
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        profile["top_values"] = [[value, int(n)] for value, n in ordered]
    accepted = ACCEPTED_VALUES.get((table.name, column))
    if accepted is not None:
        profile["unexpected_values"] = int((~stripped.str.lower().isin(accepted)).sum())
    return profile


def _frame(read: SourceFileRead) -> pd.DataFrame:
    return pd.DataFrame(read.records, columns=list(read.table.column_names), dtype=object)


def profile_table(read: SourceFileRead) -> dict[str, Any]:
    table = read.table
    frame = _frame(read)
    rows = len(frame)
    profile: dict[str, Any] = {
        "file": table.file_name,
        "file_format": {
            "size_bytes": read.facts.size_bytes,
            "sha256": read.facts.sha256,
            "utf8_bom": read.facts.has_bom,
            "line_terminator": read.facts.line_terminator,
            "multiline_records": read.multiline_records,
            "rejected_records": len(read.rejects),
            "reject_reasons": sorted({r.reason for r in read.rejects}),
        },
        "rows": rows,
        "columns": len(table.columns),
        "exact_duplicate_rows": int(frame.duplicated().sum()),
    }
    if table.primary_key:
        key = list(table.primary_key)
        profile["primary_key"] = {
            "columns": key,
            "duplicate_keys": int(frame.duplicated(subset=key).sum()),
            "blank_key_values": int((frame[key] == "").any(axis=1).sum()),
        }
    profile["single_column_key_candidates"] = [
        c for c in table.column_names if rows and frame[c].ne("").all() and frame[c].is_unique
    ]
    profile["column_profiles"] = {c: profile_column(frame[c], table, c) for c in table.column_names}
    return profile


def _relationships(reads: dict[str, SourceFileRead]) -> list[dict[str, Any]]:
    results = []
    for table in ALL_TABLES:
        for fk in table.foreign_keys:
            child = _frame(reads[table.name])
            parent = _frame(reads[fk.ref_table])
            parent_keys = set(parent[list(fk.ref_columns)].itertuples(index=False, name=None))
            child_keys = list(child[list(fk.columns)].itertuples(index=False, name=None))
            present = [k for k in child_keys if all(v != "" for v in k)]
            orphans = [k for k in present if k not in parent_keys]
            per_parent = (
                pd.Series([k[0] for k in present]).value_counts() if present else pd.Series()
            )
            results.append(
                {
                    "child": f"{table.name}.{','.join(fk.columns)}",
                    "parent": f"{fk.ref_table}.{','.join(fk.ref_columns)}",
                    "enforced": fk.enforced,
                    "child_rows_with_key": len(present),
                    "orphan_rows": len(orphans),
                    "distinct_orphan_keys": len(set(orphans)),
                    "max_children_per_parent": int(per_parent.max()) if len(per_parent) else 0,
                    "cardinality": "one-to-many"
                    if len(per_parent) and per_parent.max() > 1
                    else "one-to-one (observed)",
                }
            )
    return results


@dataclass(frozen=True, slots=True)
class DatasetProfile:
    source_label: str
    is_synthetic: bool
    tables: dict[str, dict[str, Any]]
    relationships: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset": self.source_label,
            "is_synthetic": self.is_synthetic,
            "tables": self.tables,
            "relationships": self.relationships,
        }


def profile_directory(source_dir: Path) -> DatasetProfile:
    """Profile all nine files in ``source_dir``."""
    reads = {t.name: read_source_file(source_dir / t.file_name, t) for t in ALL_TABLES}
    try:
        synthetic = identify_dataset(source_dir).is_synthetic
        label = (
            "SYNTHETIC sample data (not real Olist data)" if synthetic else "original Olist data"
        )
    except DatasetIdentityError:
        # Never present a mixed or modified folder as real data.
        synthetic = True
        label = "INVALID dataset: synthetic files mixed or modified (not real Olist data)"
    return DatasetProfile(
        source_label=label,
        is_synthetic=synthetic,
        tables={name: profile_table(read) for name, read in reads.items()},
        relationships=_relationships(reads),
    )


# ---------------------------------------------------------------- markdown
def _fmt(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    return str(value)


def render_markdown(profile: DatasetProfile) -> str:
    lines = ["# Dataset profiling report", "", f"**Dataset:** {profile.source_label}", ""]
    if profile.is_synthetic:
        lines += [
            "> ⚠️ Profile of the **synthetic** sample. It describes randomly generated "
            "test data, not the real Olist business.",
            "",
        ]
    lines += [
        "## Files",
        "",
        "| File | Rows | Cols | Size (bytes) | BOM | Line endings | Multi-line records | "
        "Rejected | Exact duplicate rows |",
        "|---|---:|---:|---:|---|---|---:|---:|---:|",
    ]
    for t in profile.tables.values():
        f = t["file_format"]
        lines.append(
            f"| `{t['file']}` | {_fmt(t['rows'])} | {t['columns']} | {_fmt(f['size_bytes'])} | "
            f"{'yes' if f['utf8_bom'] else 'no'} | {f['line_terminator']} | "
            f"{_fmt(f['multiline_records'])} | {_fmt(f['rejected_records'])} | "
            f"{_fmt(t['exact_duplicate_rows'])} |"
        )
    lines += [
        "",
        "## Keys",
        "",
        "| Table | Primary key | Duplicate keys | Blank key values | "
        "Single-column key candidates |",
        "|---|---|---:|---:|---|",
    ]
    for name, t in profile.tables.items():
        pk = t.get("primary_key")
        candidates = ", ".join(f"`{c}`" for c in t["single_column_key_candidates"]) or "none"
        if pk:
            lines.append(
                f"| {name} | `{', '.join(pk['columns'])}` | {_fmt(pk['duplicate_keys'])} | "
                f"{_fmt(pk['blank_key_values'])} | {candidates} |"
            )
        else:
            lines.append(f"| {name} | none | - | - | {candidates} |")
    lines += [
        "",
        "## Relationships",
        "",
        "| Child | Parent | Enforced | Rows with key | Orphan rows | Max children per parent | "
        "Cardinality |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for r in profile.relationships:
        lines.append(
            f"| `{r['child']}` | `{r['parent']}` | {'yes' if r['enforced'] else 'no (soft)'} | "
            f"{_fmt(r['child_rows_with_key'])} | {_fmt(r['orphan_rows'])} | "
            f"{_fmt(r['max_children_per_parent'])} | {r['cardinality']} |"
        )
    for name, t in profile.tables.items():
        lines += [
            "",
            f"## {name} (`{t['file']}`)",
            "",
            "| Column | Contract type | Inferred | Missing | Missing % | Distinct | Length | "
            "Whitespace | Invalid for type | Notes |",
            "|---|---|---|---:|---:|---:|---|---:|---:|---|",
        ]
        for column, c in t["column_profiles"].items():
            notes = []
            if "distribution" in c:
                d = c["distribution"]
                notes.append(
                    f"min {_fmt(d['min'])} / median {_fmt(d['median'])} / max {_fmt(d['max'])}, "
                    f"mean {_fmt(d['mean'])}"
                )
            if "date_range" in c:
                dr = c["date_range"]
                notes.append(
                    f"{dr['min']} → {dr['max']}"
                    + (" (midnight only)" if dr["midnight_only"] else "")
                )
            if c.get("values_with_uppercase"):
                notes.append(f"{_fmt(c['values_with_uppercase'])} with upper case")
            if c.get("values_with_non_ascii"):
                notes.append(f"{_fmt(c['values_with_non_ascii'])} non-ASCII")
            if c.get("values_with_line_breaks"):
                notes.append(f"{_fmt(c['values_with_line_breaks'])} with line breaks")
            if "unexpected_values" in c:
                notes.append(f"{_fmt(c['unexpected_values'])} unexpected values")
            if "top_values" in c:
                top = ", ".join(f"{v} ({_fmt(n)})" for v, n in c["top_values"][:5])
                notes.append(f"top: {top}")
            length = f"{_fmt(c['min_length'])} to {_fmt(c['max_length'])}"
            lines.append(
                f"| `{column}` | {c['contract_type']} | {c['inferred_type']} "
                f"| {_fmt(c['missing'])} | {_fmt(c['missing_pct'])} | {_fmt(c['distinct'])} "
                f"| {length} | {_fmt(c['leading_trailing_whitespace'])} "
                f"| {_fmt(c['invalid_for_contract_type'])} | "
                f"{'; '.join(notes)} |"
            )
    return "\n".join(lines) + "\n"


def write_profile(
    profile: DatasetProfile, output_dir: Path, stem: str = "profiling_report"
) -> tuple[Path, Path]:
    """Write ``<stem>.md`` and ``<stem>.json`` (LF, UTF-8); return their paths."""
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_dir / f"{stem}.md"
    json_path = output_dir / f"{stem}.json"
    md_path.write_text(render_markdown(profile), encoding="utf-8", newline="\n")
    json_path.write_text(
        json.dumps(profile.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return md_path, json_path


def main(argv: list[str] | None = None) -> int:
    """CLI: ``olist-profile [SOURCE_DIR] [--output DIR]``."""
    parser = argparse.ArgumentParser(description="Profile the nine Olist CSV files.")
    parser.add_argument("source", nargs="?", type=Path, help="Folder with the CSV files.")
    parser.add_argument("--output", type=Path, help="Report folder (default: OLIST_REPORTS_DIR).")
    args = parser.parse_args(argv)
    from olist_analytics.config import ConfigError, load_settings

    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    source: Path = args.source or settings.raw_data_dir
    output: Path = args.output or settings.reports_dir
    try:
        profile = profile_directory(source)
    except SourceContractError as exc:
        print(f"Source error: {exc}", file=sys.stderr)
        return 1
    md_path, json_path = write_profile(profile, output)
    print(f"Profiled {len(profile.tables)} files from {source}")
    print(f"  {md_path}\n  {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
