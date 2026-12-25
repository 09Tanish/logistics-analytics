"""Open the dashboard in Chrome and compare it with the committed reports.

    python scripts/ci/verify_dashboard.py SITE [--label "MySQL 8.0"] [--since TIME]

SITE is the output folder of ``olist-dashboard`` or the address of the public
page. It passes only if

* ``kpis.json`` is labelled SYNTHETIC and holds exactly the KPIs, check counts
  and warnings of the reports in ``docs/reports``;
* the browser draws the page and has nothing to report: no script error, and
  nothing that the page's security policy had to block;
* for every range of months, the orders, items and payments behind the KPIs add up
  to them;
* the page says that the data is synthetic, and every headline number, bar and
  table cell shows the value in ``kpis.json``: for all months, for some months, and
  with the details of a KPI open;
* with ``--since``: the pipeline run that it shows finished at TIME or later.

After publishing, GitHub may show the previous page for some minutes. A public
page therefore gets twelve minutes to pass.

Needs Google Chrome or Chromium, and nothing but Python's standard library.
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
import time
from calendar import month_abbr
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen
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
TOP_SELLERS = 10
NOT_SHOWN = {
    *("sort_order", "check_id", "order_item_id", "payment_sequential"),
    *("is_delivered", "is_late"),
}
# The rows behind a KPI view and the columns that name one of its rows.
BEHIND: dict[str, tuple[str, tuple[str, ...]]] = {
    "kpi_overview": ("detail_orders", ()),
    "kpi_by_customer_state": ("detail_orders", ("customer_state",)),
    "kpi_by_route": ("detail_items", ("seller_state", "customer_state")),
    "kpi_by_seller": ("detail_items", ("seller_id",)),
    "kpi_by_category": ("detail_items", ("category",)),
    "kpi_by_delivery_result": ("detail_orders", ("delivery_result",)),
    "kpi_by_payment_type": ("detail_payments", ("payment_type",)),
    "kpi_by_order_status": ("detail_orders", ("order_status",)),
}
VOID_ELEMENTS = {"br", "hr", "img", "input", "link", "meta"}
PATIENCE, PAUSE = 12 * 60, 15  # seconds; GitHub's servers keep a page for ten minutes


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
    problems = [f"kpis.json differs from the committed reports: {name}" for name in found]
    return problems or [*range_problems(export), *detail_problems(export)]


def range_problems(export: Mapping[str, Any]) -> list[str]:
    """Missing ranges, and ranges of all months that differ from the KPI views."""
    months = _months(export)
    wanted = {f"{first}/{last}" for first in months for last in months if first <= last}
    whole = (months[0], months[-1])
    found = [
        view
        for view in BEHIND
        if export["ranges"][view]["rows"].keys() != wanted
        or _rows_of(export, view, whole) != export["kpis"][view]
    ]
    return [f"kpis.json has wrong ranges of months: {view}" for view in found]


def detail_problems(export: Mapping[str, Any]) -> list[str]:
    """KPIs that the orders, items and payments behind them do not add up to."""
    found = []
    for view, (detail, keys) in BEHIND.items():
        by_month = defaultdict(list)
        for line in _named(export["details"][detail]):
            by_month[line["calendar_month"]].append(line)
        for period in export["ranges"][view]["rows"]:
            first, _, last = period.partition("/")
            groups = defaultdict(list)
            for month in by_month:
                if first <= month <= last:
                    for line in by_month[month]:
                        groups[tuple(line[key] for key in keys)].append(line)
            rows = {
                tuple(row[key] for key in keys): row
                for row in _rows_of(export, view, (first, last))
            }
            if rows.keys() != groups.keys() or not all(
                _adds_up(rows[key], lines, detail) for key, lines in groups.items()
            ):
                found.append(f"{view} for {period} does not match its {detail}")
                break
    return found


def _adds_up(row: Mapping[str, Any], lines: Sequence[Mapping[str, Any]], detail: str) -> bool:
    totals: dict[str, float] = {
        "orders": len({line["order_id"] for line in lines}),
        "delivered_orders": len({line["order_id"] for line in lines if line["is_delivered"]}),
        "late_orders": len({line["order_id"] for line in lines if line["is_late"]}),
        "items": len(lines),
        "payments": len(lines),
    }
    for column in ("item_value", "freight_value", "payment_value", "reviews"):
        if column in lines[0]:
            totals[column] = round(sum(line[column] for line in lines), 2)
    if detail == "detail_orders":  # each line is an order with some items
        del totals["items"]
    return all(row[column] == total for column, total in totals.items() if column in row)


def _months(export: Mapping[str, Any]) -> list[str]:
    return sorted(row["calendar_month"] for row in export["kpis"]["kpi_by_month"])


def _named(table: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]


def _rows_of(export: Mapping[str, Any], view: str, period: tuple[str, str]) -> list[dict[str, Any]]:
    """The rows of a KPI view for a range of months."""
    first, last = period
    if view in export["ranges"]:
        table = export["ranges"][view]
        return _named({**table, "rows": table["rows"][f"{first}/{last}"]})
    rows: list[dict[str, Any]] = export["kpis"][view]
    return [row for row in rows if first <= row["calendar_month"] <= last]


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


def open_page(browser: str, address: str) -> tuple[Element, list[str]]:
    """The page after its script has run, and everything the browser logged about it."""
    host = urlsplit(address).hostname  # none for a file
    command = [
        browser,
        "--headless",
        "--dump-dom",
        "--enable-logging=stderr",
        "--no-first-run",
        "--no-proxy-server",
        # No network at all, except for the server of a public page.
        "--host-resolver-rules=MAP * ~NOTFOUND" + (f", EXCLUDE {host}" if host else ""),
    ]
    if hasattr(os, "geteuid") and os.geteuid() == 0:  # Chrome's sandbox does not work as root
        command.append("--no-sandbox")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        result = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [*command, f"--user-data-dir={profile}", address],
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=True,
        )
    reader = _Reader()
    reader.feed(result.stdout)
    logged = [line for line in result.stderr.splitlines() if ":CONSOLE" in line]
    return reader.tree.close(), logged


def page_problems(
    export: Mapping[str, Any],
    page: Element,
    logged: Sequence[str],
    period: tuple[str, str] | None = None,
    details: tuple[str, Mapping[str, str]] | None = None,
) -> list[str]:
    """Everything that is wrong with the page; empty if it shows ``export``.

    ``period`` is the first and the last month that it was opened with, and ``details``
    the open list (``orders``, ``items`` or ``payments``) with its filters.
    """
    found = [f"the browser reports: {line[:300]}" for line in logged]
    if "Synthetic data." not in _text(page.find(".//*[@class='notice']")):
        found.append("the notice about synthetic data is missing")
    problem = page.find(".//*[@id='problem']")
    if (
        page.find(".//*[@id='loading']") is not None
        or problem is None
        or problem.get("hidden") is None
    ):
        return [*found, "the page could not draw the dashboard"]
    broken = [
        node.get("id") for node in page.iter("section") if node.get("class", "").endswith("broken")
    ]
    if broken:
        return [*found, f"the page could not draw {', '.join(map(str, broken))}"]

    months = _months(export)
    first, last = period or (months[0], months[-1])
    kpis = {view: _rows_of(export, view, (first, last)) for view in export["kpis"]}
    checks = export["checks"]
    finished = datetime.fromisoformat(export["run_finished_at_utc"])
    run = (
        f"Last run: {finished.day} {month_abbr[finished.month]} {finished:%Y, %H:%M} UTC, "
        f"on {export['database']}. Of {checks['total']} data checks, {checks['failed']} "
        f"failed and {checks['warnings']} gave a warning."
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
    for chart in ("trend", "stages"):
        # Without deliveries there is nothing to draw, and the page says so.
        content = "svg" if kpis["kpi_overview"][0]["delivered_orders"] else "p[@class='nothing']"
        if page.find(f".//*[@data-chart='{chart}']//{content}") is None:
            found.append(f"chart {chart!r} is empty")
    for chart, (view, name, column) in BARS.items():
        bars = [
            {
                name: _text(item.find(".//*[@class='name']")),
                column: _text(item.find(".//*[@class='value']")),
            }
            for item in page.findall(f".//*[@data-chart='{chart}']//li")
        ]
        if not _same([{name: row[name], column: row[column]} for row in kpis[view]], bars):
            found.append(f"chart {chart!r} is wrong")
    values = [
        _text(node) for node in page.findall(".//*[@data-chart='sellers']//*[@class='value']")
    ]
    best = sorted((row["on_time_pct"] for row in kpis["kpi_by_seller"]), key=_first_highest)
    if len(values) != len(best[:TOP_SELLERS]) or not all(map(_shows, values, best)):
        found.append("chart 'sellers' is wrong")
    if _status_months(page) != _status_counts(export, [m for m in months if first <= m <= last]):
        found.append("chart 'status-months' is wrong")
    for table, rows in {**kpis, "warnings": export["warnings"]}.items():
        if not _same(rows, _table(page, table)):
            found.append(f"table {table!r} is wrong")
    dialog = page.find(".//dialog")
    if dialog is None or (dialog.get("open") is not None) != (details is not None):
        found.append("the details are open or closed by mistake")
    elif details is not None:
        show, filters = details
        rows = [
            {
                name: value
                for name, value in row.items()
                if name not in ("calendar_month", "reviews")
            }
            for row in _named(export["details"][f"detail_{show}"])
            if first <= row["calendar_month"] <= last
            and all(str(row[column]) == value for column, value in filters.items())
        ]
        if not _same(rows, _table(page, "details")):
            found.append("table 'details' is wrong")
    return found


def _first_highest(value: float | None) -> float:
    return 1.0 if value is None else -value


def _status_months(page: Element) -> dict[str, list[str]]:
    lines = page.findall(".//*[@data-chart='status-months']//tbody/tr")
    return {_text(line[0]).lower(): [_text(cell) for cell in line[1:]] for line in lines}


def _status_counts(export: Mapping[str, Any], months: Sequence[str]) -> dict[str, list[str]]:
    counts: dict[str, list[str]] = {}
    for index, month in enumerate(months):
        for row in _rows_of(export, "kpi_by_order_status", (month, month)):
            cells = counts.setdefault(row["order_status"], [""] * len(months))
            cells[index] = f"{row['orders']:,}"
    return counts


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
def site_problems(browser: str, site: str, since: datetime | None = None) -> list[str]:
    """Everything that is wrong with a folder or a public page; empty if it passes."""
    if site.startswith(("https://", "http://")):
        page = site.rstrip("/") + "/"
        with urlopen(f"{page}kpis.json", timeout=30) as response:  # noqa: S310 - checked above
            export = json.load(response)
    else:
        page = (Path(site) / "index.html").resolve().as_uri()
        export = json.loads((Path(site) / "kpis.json").read_text(encoding="utf-8"))
    finished = export["run_finished_at_utc"]
    if since is not None and datetime.fromisoformat(finished) < since:
        return [f"it shows an older pipeline run, finished {finished}"]
    if found := data_problems(export):
        return [*found, *page_problems(export, *open_page(browser, page))]
    period = (_months(export)[2], _months(export)[4])
    months = f"from={period[0]}&to={period[1]}"
    state = export["details"]["detail_orders"]["rows"][0][3]
    late: dict[str, str] = {"customer_state": state, "is_late": "1"}
    for name, fragment, chosen, details in (
        ("all months", "", None, None),
        ("some months", months, period, None),
        ("details", f"show=orders&{urlencode(late)}", None, ("orders", late)),
        ("details of some months", f"{months}&show=items", period, ("items", {})),
    ):
        opened = open_page(browser, f"{page}#{fragment}" if fragment else page)
        found += [
            f"{name}: {problem}" for problem in page_problems(export, *opened, chosen, details)
        ]
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the dashboard of the synthetic sample.")
    parser.add_argument("site", help="Output folder of olist-dashboard, or a web address")
    parser.add_argument("--label", help="Name for the summary (default: SITE)")
    parser.add_argument(
        "--since",
        type=datetime.fromisoformat,
        metavar="TIME",
        help="Only accept a pipeline run that finished at TIME or later (ISO 8601 with time zone)",
    )
    args = parser.parse_args(argv)
    label = args.label or args.site
    browser = find_browser()
    if browser is None:
        print(f"verify_dashboard: needs one of {', '.join(BROWSERS)}", file=sys.stderr)
        return 2
    give_up = time.monotonic() + (PATIENCE if "://" in args.site else 0)
    while True:
        try:
            found, code = site_problems(browser, args.site, args.since), 1
        except (OSError, ValueError, LookupError, subprocess.SubprocessError) as exc:
            found, code = [f"{type(exc).__name__}: {exc}"], 2
        if not found or time.monotonic() >= give_up:
            break
        print(f"{label}: not yet ({found[0][:200]})", flush=True)
        time.sleep(PAUSE)
    if found:
        print(f"{label}: dashboard verification FAILED", file=sys.stderr)
        for problem in found:
            print(f"  - {problem}", file=sys.stderr)
        return code
    expected = committed_export()
    line = (
        f"{label}: the dashboard shows {len(expected['kpis'])} KPI views and the results of "
        f"{expected['checks']['total']} checks, equal to the committed reports (synthetic data)"
    )
    print(line)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(f"{line}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
