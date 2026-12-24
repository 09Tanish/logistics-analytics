"""Open the built dashboard in Chrome and compare it with the committed reports.

    python scripts/ci/verify_dashboard.py FOLDER [--label "MySQL 8.0"]

FOLDER is the output of ``olist-dashboard``. It passes only if

* ``kpis.json`` is labelled SYNTHETIC and holds exactly the KPIs, check counts
  and warnings of the reports in ``docs/reports``;
* the browser draws the page and has nothing to report: no script error, and
  nothing that the page's security policy had to block;
* the page says that the data is synthetic, and every headline number, bar and
  table cell shows the value in ``kpis.json``.

Needs Google Chrome or Chromium.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from calendar import month_abbr
from collections.abc import Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element, TreeBuilder

REPORTS = Path(__file__).resolve().parents[2] / "docs" / "reports"
BROWSERS = ("google-chrome", "chromium", "chromium-browser")
HEADLINES = {
    "on_time_pct",
    "orders",
    "avg_delivery_days",
    "avg_days_late",
    "freight_pct",
    "avg_review_score",
}
# Bar chart: its view, the column with the names and the column with the values.
BARS = {
    "states": ("kpi_by_customer_state", "customer_state", "on_time_pct"),
    "categories": ("kpi_by_category", "category", "item_value"),
    "results": ("kpi_by_delivery_result", "delivery_result", "orders"),
    "reviews": ("kpi_by_delivery_result", "delivery_result", "avg_review_score"),
    "payments": ("kpi_by_payment_type", "payment_type", "payment_value_pct"),
    "status": ("kpi_by_order_status", "order_status", "orders_pct"),
}
NOT_SHOWN = {"sort_order", "check_id"}
VOID_ELEMENTS = {"br", "hr", "img", "input", "link", "meta"}


# ---------------------------------------------------------------- the data file
def committed_export() -> dict[str, Any]:
    """What ``kpis.json`` must hold, apart from the run time and the database."""
    quality = json.loads((REPORTS / "data_quality_report_synthetic.json").read_text("utf-8"))
    kpis = {}
    for section in (REPORTS / "kpi_report_synthetic.md").read_text("utf-8").split("\n## ")[1:]:
        lines = [line for line in section.splitlines() if line.startswith("|")]
        columns, _, *rows = ([_value(cell) for cell in line[1:-1].split("|")] for line in lines)
        if columns == ["KPI", "Value"]:  # one KPI per line
            columns, rows = [row[0] for row in rows], [[row[1] for row in rows]]
        kpis[section.split("`")[1]] = [dict(zip(columns, row, strict=True)) for row in rows]
    warnings = [
        {key: result[key] for key in ("check_id", "description", "violations")}
        for result in sorted(quality["results"], key=lambda result: str(result["check_id"]))
        if result["status"] != "passed"
    ]
    return {
        "dataset": quality["dataset"],
        "checks": quality["summary"],
        "warnings": warnings,
        "kpis": kpis,
    }


def _value(cell: str) -> Any:
    text = cell.strip()
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d+", text):
        return float(text)
    return text or None


def data_problems(export: Mapping[str, Any]) -> list[str]:
    """Differences between ``kpis.json`` and the committed reports."""
    expected = committed_export()
    kpis = expected.pop("kpis")
    found = [name for name, value in expected.items() if export.get(name) != value]
    if not str(export["dataset"]).startswith("SYNTHETIC"):
        found.append("the SYNTHETIC label")
    views = {**kpis, **export["kpis"]}
    found += [view for view in views if export["kpis"].get(view) != kpis.get(view)]
    return [f"kpis.json differs from the committed reports: {name}" for name in found]


# ---------------------------------------------------------------- the page
class _Reader(HTMLParser):
    """Builds an element tree from the HTML that the browser returns."""

    def __init__(self) -> None:
        super().__init__()
        self.tree = TreeBuilder()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tree.start(tag, {name: value or "" for name, value in attrs})
        if tag in VOID_ELEMENTS:
            self.tree.end(tag)

    def handle_endtag(self, tag: str) -> None:
        self.tree.end(tag)

    def handle_data(self, data: str) -> None:
        self.tree.data(data)


def find_browser() -> str | None:
    return next(filter(None, map(shutil.which, BROWSERS)), None)


def open_page(browser: str, page: Path) -> tuple[Element, list[str]]:
    """The page after its script has run, and everything the browser logged about it."""
    command = [
        browser,
        "--headless",
        "--dump-dom",
        "--enable-logging=stderr",
        "--no-first-run",
        "--no-proxy-server",
        "--host-resolver-rules=MAP * ~NOTFOUND",  # no network at all
    ]
    if hasattr(os, "geteuid") and os.geteuid() == 0:  # Chrome's sandbox does not work as root
        command.append("--no-sandbox")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        result = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [*command, f"--user-data-dir={profile}", page.resolve().as_uri()],
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=True,
        )
    reader = _Reader()
    reader.feed(result.stdout)
    logged = [line for line in result.stderr.splitlines() if ":CONSOLE" in line]
    return reader.tree.close(), logged


def page_problems(export: Mapping[str, Any], page: Element, logged: Sequence[str]) -> list[str]:
    """Everything that is wrong with the page; empty if it shows ``export``."""
    found = [f"the browser reports: {line[:300]}" for line in logged]
    if "Synthetic data." not in _text(page.find(".//*[@class='notice']")):
        found.append("the notice about synthetic data is missing")
    if page.find(".//*[@id='fallback']") is not None:
        return [*found, "the page could not draw the dashboard"]

    kpis, checks = export["kpis"], export["checks"]
    run = (
        f"{export['run_finished_at_utc'][11:16]} UTC, on {export['database']}. Of "
        f"{checks['total']} data checks, {checks['failed']} failed and "
        f"{checks['warnings']} gave a warning."
    )
    if run not in _text(page.find(".//*[@id='run']")):
        found.append("the run time or the check counts are wrong")
    tiles = {
        str(node.get("data-column")): _text(node)
        for node in page.findall(".//*[@id='tiles']//*[@data-column]")
    }
    overview = {column: kpis["kpi_overview"][0][column] for column in HEADLINES}
    if not _same([overview], [tiles]):
        found.append("the headline numbers are wrong")
    for chart in ("on-time", "stages"):
        if page.find(f".//*[@data-chart='{chart}']//svg") is None:
            found.append(f"chart {chart!r} is empty")
    for chart, (view, name, column) in BARS.items():
        bars = [
            {name: item.text or "", column: _text(item.find(".//*[@class='value']"))}
            for item in page.findall(f".//*[@data-chart='{chart}']//li")
        ]
        if not _same([{name: row[name], column: row[column]} for row in kpis[view]], bars):
            found.append(f"chart {chart!r} is wrong")
    for table, rows in {**kpis, "warnings": export["warnings"]}.items():
        if not _same(rows, _table(page, table)):
            found.append(f"table {table!r} is wrong")
    return found


def _text(node: Element | None) -> str:
    return "" if node is None else "".join(node.itertext())


def _table(page: Element, name: str) -> list[dict[str, str]]:
    """The rows of a table by column. The overview has one KPI per line."""
    lines = page.findall(f".//*[@data-table='{name}']//tbody/tr")
    if name == "kpi_overview":
        return [{str(line.get("data-column")): _text(line[1]) for line in lines}]
    heads = page.findall(f".//*[@data-table='{name}']//thead//th")
    columns = [str(head.get("data-column")) for head in heads]
    return [dict(zip(columns, map(_text, line), strict=True)) for line in lines]


def _same(rows: Sequence[Mapping[str, Any]], shown: Sequence[Mapping[str, str]]) -> bool:
    """True if the page shows these rows and no others, in any order."""
    left = list(shown)
    for row in rows:
        values = {column: value for column, value in row.items() if column not in NOT_SHOWN}
        for candidate in left:
            if candidate.keys() == values.keys() and all(
                _shows(candidate[column], value) for column, value in values.items()
            ):
                left.remove(candidate)
                break
        else:
            return False
    return not left


def _shows(text: str, value: Any) -> bool:
    """True if ``text`` is how the page writes ``value``."""
    if value is None:
        return text == "–"  # noqa: RUF001 - the dash on the page
    if not isinstance(value, str):
        number = re.fullmatch(r"(R\$\xa0)?(-?[\d,]+(?:\.\d+)?)%?", text)
        if number is None:
            return False
        rounding = 0.5 if number[1] else 0  # amounts beside bars have no cents
        return bool(abs(float(number[2].replace(",", "")) - value) <= rounding)
    if date := re.fullmatch(r"(\d{4})-(\d\d)(?:-(\d\d))?", value):
        year, month, day = date.groups()
        return text == f"{f'{int(day)} ' if day else ''}{month_abbr[int(month)]} {year}"
    return (
        text.lower().replace("_", " ") == value.lower().replace("_", " ")
        or text.endswith(f" ({value})")  # a state: "Bahia (BA)" for BA
        or text == f"{value[:8]}…"  # a seller ID
    )


# ---------------------------------------------------------------- command line
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the dashboard of the synthetic sample.")
    parser.add_argument("folder", type=Path, help="Output folder of olist-dashboard")
    parser.add_argument("--label", default="database", help="Engine name for the summary")
    args = parser.parse_args(argv)
    browser = find_browser()
    if browser is None:
        print(f"verify_dashboard: needs one of {', '.join(BROWSERS)}", file=sys.stderr)
        return 2
    try:
        export = json.loads((args.folder / "kpis.json").read_text(encoding="utf-8"))
        page, logged = open_page(browser, args.folder / "index.html")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"verify_dashboard: {exc}", file=sys.stderr)
        return 2
    found = [*data_problems(export), *page_problems(export, page, logged)]
    if found:
        print(f"{args.label}: dashboard verification FAILED", file=sys.stderr)
        for problem in found:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    line = (
        f"{args.label}: the dashboard shows {len(export['kpis'])} KPI views and the results of "
        f"{export['checks']['total']} checks, equal to the committed reports (synthetic data)"
    )
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
