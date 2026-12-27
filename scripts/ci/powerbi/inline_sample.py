"""Copy the Power BI project and give it the SYNTHETIC sample instead of a server.

    python scripts/ci/powerbi/inline_sample.py sample.json FOLDER

A GitHub runner with Power BI Desktop has no MySQL server. The copy in FOLDER differs from
``powerbi/`` in two places of ``expressions.tmdl`` only:

* the function ``Warehouse table`` returns the rows of the sample, with the types that the
  MySQL connector gives them;
* the parameter ``Warehouse schema`` names the schema that the sample came from.

Everything else is what users open: M steps, relationships, measures and pages.
``powerbi/`` itself is never changed.

The connector can return DATE as a date or with a time, and TINYINT(1) as a number or as
true and false, depending on its version and options. The copy therefore has both forms:
``Connector types`` inside the function is "exact" and desktop.ps1 refreshes the model a
second time with "loose". The result must be the same.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from validate import ValidationError, read_sample

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / "powerbi"
EXPRESSIONS = Path("olist.SemanticModel") / "definition" / "expressions.tmdl"
# desktop.ps1 replaces this text for its second refresh.
SWITCH = 'ConnectorTypes = "exact"'

_M_TYPES = {
    "int": "Int64.Type",
    "flag": "Int64.Type",
    "decimal": "Decimal.Type",
    "double": "Double.Type",
    "date": "date",
    "datetime": "datetime",
    "text": "text",
}


def m_text(value: str) -> str:
    """A text in M. ``#(`` would start an escape sequence."""
    escaped = value.replace("#(", "#(#)(").replace('"', '""')
    for character, code in (("\r", "cr"), ("\n", "lf"), ("\t", "tab")):
        escaped = escaped.replace(character, f"#({code})")
    return f'"{escaped}"'


def m_value(value: Any, kind: str) -> str:
    if value is None:
        return "null"
    if kind == "text":
        return m_text(value)
    if kind == "date":
        year, month, day = (int(part) for part in value.split("-"))
        return f"#date({year}, {month}, {day})"
    if kind == "datetime":
        year, month, day, hour, minute, second = (int(x) for x in re.split(r"[-T:]", value))
        return f"#datetime({year}, {month}, {day}, {hour}, {minute}, {second})"
    return str(value)


def m_table(table: Mapping[str, Any]) -> str:
    columns = ", ".join(
        f"{column['name']} = {_M_TYPES[column['type']]}" for column in table["columns"]
    )
    kinds = [column["type"] for column in table["columns"]]
    rows = ", ".join(
        "{" + ", ".join(m_value(v, kind) for v, kind in zip(row, kinds, strict=True)) + "}"
        for row in table["rows"]
    )
    return f"#table(type table [{columns}], {{{rows}}})"


def m_function(sample: Mapping[str, Any]) -> list[str]:
    """The lines of the function that replaces ``Warehouse table``."""
    names, flags, dates = list(sample["tables"]), [], []
    for table in sample["tables"].values():
        flags += [column["name"] for column in table["columns"] if column["type"] == "flag"]
        dates += [column["name"] for column in table["columns"] if column["type"] == "date"]
    listed = {
        key: "{" + ", ".join(m_text(name) for name in sorted(set(columns))) + "}"
        for key, columns in (("flags", flags), ("dates", dates))
    }
    rows = [f"        {name} = {m_table(sample['tables'][name])}" for name in names]
    return [
        "(name as text) as table =>",
        "let",
        f"    {SWITCH},",
        "    Tables = [",
        *(line + "," for line in rows[:-1]),
        rows[-1],
        "    ],",
        "    Exact = Record.Field(Tables, name),",
        "    Present = (names) => List.Intersect({names, Table.ColumnNames(Exact)}),",
        f"    Flags = Present({listed['flags']}),",
        f"    Dates = Present({listed['dates']}),",
        "    Loose = Table.TransformColumnTypes(",
        "        Exact,",
        "        List.Transform(Flags, each {_, type logical})",
        "            & List.Transform(Dates, each {_, type datetime})",
        "    )",
        "in",
        '    if ConnectorTypes = "loose" then Loose else Exact',
    ]


def replace_expressions(tmdl: str, sample: Mapping[str, Any]) -> str:
    """``expressions.tmdl`` with the function and the parameter for the sample."""
    schema, parameters = re.subn(
        r"^(expression 'Warehouse schema' = )\"[^\"]*\"",
        lambda match: match[1] + m_text(sample["schema"]),
        tmdl,
        flags=re.M,
    )
    lines = schema.splitlines()
    starts = [i for i, x in enumerate(lines) if re.match(r"expression 'Warehouse table'\s*=", x)]
    if parameters != 1 or len(starts) != 1:
        raise ValidationError(
            "expressions.tmdl must define 'Warehouse schema' and 'Warehouse table' once each"
        )
    start = end = starts[0]
    if lines[start].rstrip().endswith("```"):  # the expression stands between two fences
        end = next(i for i in range(start + 1, len(lines)) if lines[i].strip() == "```")
    else:  # it goes on as long as lines are indented deeper than a property, or empty
        while end + 1 < len(lines) and re.match(r"\t\t|\s*$", lines[end + 1]):
            end += 1
    body = [f"\t\t{line}" for line in m_function(sample)]
    changed = [*lines[:start], "expression 'Warehouse table' =", *body, "", *lines[end + 1 :]]
    return "\n".join(changed).rstrip("\n") + "\n"


def copy_project(sample: Mapping[str, Any], target: Path, project: Path = PROJECT) -> Path:
    """Write the copy into the new folder ``target``; return its ``.pbip`` file."""
    if not str(sample["schema"]).startswith("olist_test_"):
        raise ValidationError(f"{sample['schema']} is not a schema of the synthetic sample")
    if target.resolve().is_relative_to(project.resolve()):
        raise ValidationError(f"The copy must not be inside {project.name}/")
    if target.exists():
        raise ValidationError(f"{target} exists already")
    shutil.copytree(project, target, ignore=shutil.ignore_patterns(".pbi", "*.pbix"))
    path = target / EXPRESSIONS
    path.write_text(
        replace_expressions(path.read_text(encoding="utf-8"), sample),
        encoding="utf-8",
        newline="\n",
    )
    return target / "olist.pbip"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Copy powerbi/ with the synthetic sample inside.")
    parser.add_argument("sample", type=Path, help="JSON file of export_sample.py")
    parser.add_argument("folder", type=Path, help="New folder for the copy")
    args = parser.parse_args(argv)
    try:
        project = copy_project(read_sample(args.sample), args.folder)
    except (OSError, ValueError, KeyError, ValidationError) as exc:
        print(f"inline_sample: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote {project}: SYNTHETIC sample inside. Do not commit it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
