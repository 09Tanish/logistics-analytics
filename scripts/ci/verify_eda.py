"""Compare the analysis of the SYNTHETIC sample with the committed reports.

    olist-eda --schema-prefix olist_test --output DIR
    python scripts/ci/verify_eda.py DIR [--label "TiDB 8.5"]    compare
    python scripts/ci/verify_eda.py DIR --write                 update the reports

Both Markdown files must be identical on every engine, except for the memory of the
tables, which depends on the version of Python. Pictures can differ in a few
pixels between versions of Matplotlib, so for them it checks that every chart exists, is
linked, is not empty and carries the label of its data.
"""

from __future__ import annotations

import argparse
import difflib
import os
import re
import shutil
import sys
from pathlib import Path

REPORTS = Path(__file__).resolve().parents[2] / "docs" / "reports"
TEXTS = ("eda_report_synthetic.md", "eda_insights_synthetic.md")
CHARTS = "eda_charts_synthetic"
LABEL = b"Olist EDA chart. Dataset: SYNTHETIC"
MIN_BYTES = 5_000  # an empty picture of this size is smaller

# | `fact_orders` | rows | columns | memory in MB | repeated rows |
MEMORY = re.compile(r"^(\| `(?:dim|fact)_\w+` \| [\d,]+ \| \d+ \| )[\d,.]+( \| [\d,]+ \|)$", re.M)


def _read(path: Path) -> str:
    return MEMORY.sub(r"\1(memory)\2", path.read_text(encoding="utf-8"))


def text_problems(folder: Path, committed: Path = REPORTS) -> list[str]:
    """Differences between the new and the committed Markdown files."""
    problems = []
    for name in TEXTS:
        if not (folder / name).is_file():
            problems.append(f"{name} is missing")
            continue
        old, new = (_read(x / name) for x in (committed, folder))
        if new != old:
            diff = difflib.unified_diff(
                old.splitlines(), new.splitlines(), "committed", "new", lineterm="", n=0
            )
            problems += [f"{name} differs from the committed file:", *list(diff)[:40]]
    return problems


def chart_problems(folder: Path) -> list[str]:
    """Charts that are missing, not linked, empty or without their label."""
    report = (folder / TEXTS[0]).read_text(encoding="utf-8")
    linked = set(re.findall(rf"\]\({CHARTS}/([\w-]+\.png)\)", report))
    found = {path.name for path in (folder / CHARTS).glob("*.png")}
    problems = [f"{name} is missing" for name in sorted(linked - found)]
    problems += [f"{name} is not in the report" for name in sorted(found - linked)]
    if not linked:
        problems.append("the report links no charts")
    for name in sorted(found):
        content = (folder / CHARTS / name).read_bytes()
        if len(content) < MIN_BYTES:
            problems.append(f"{name} is empty")
        if LABEL not in content:
            problems.append(f"{name} is not labelled as synthetic")
    return problems


def _write(folder: Path) -> None:
    for name in TEXTS:
        shutil.copyfile(folder / name, REPORTS / name)
    (REPORTS / CHARTS).mkdir(exist_ok=True)
    for old in (REPORTS / CHARTS).glob("*.png"):
        old.unlink()
    for new in (folder / CHARTS).glob("*.png"):
        shutil.copyfile(new, REPORTS / CHARTS / new.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the analysis of the synthetic sample.")
    parser.add_argument("folder", type=Path, help="Output folder of olist-eda")
    parser.add_argument("--label", default="database", help="Engine name for the summary")
    parser.add_argument("--write", action="store_true", help="Update the committed files")
    args = parser.parse_args(argv)
    missing = [name for name in TEXTS if not (args.folder / name).is_file()]
    if missing:
        print(f"{args.label}: not found: {', '.join(missing)}", file=sys.stderr)
        return 1
    problems = chart_problems(args.folder)
    if args.write and not problems:
        _write(args.folder)
        print(f"Updated {REPORTS}")
        return 0
    if not args.write:
        problems += text_problems(args.folder)
    if problems:
        print(f"{args.label}: the analysis is wrong", *problems, sep="\n", file=sys.stderr)
        return 1
    charts = len(list((args.folder / CHARTS).glob("*.png")))
    line = f"{args.label}: analysis identical to the committed reports, {charts} charts"
    print(f"{line} (synthetic data)")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(f"{line} (synthetic data)\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
