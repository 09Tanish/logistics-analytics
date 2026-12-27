"""Keep the documentation in step with the code."""

from __future__ import annotations

import re
from pathlib import Path

from olist_analytics.cleaning import RULES
from olist_analytics.quality import all_checks
from olist_analytics.warehouse import KPI_VIEWS, WAREHOUSE_TABLES

DOCS = Path(__file__).parents[1] / "docs"
SQL = Path(__file__).parents[1] / "sql"


def _read(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def test_every_cleaning_rule_is_documented() -> None:
    text = _read("CLEANING_RULES.md")
    missing = [rule for rule in RULES if f"`{rule}`" not in text]
    assert not missing, missing


def test_data_dictionary_covers_every_staging_and_warehouse_table() -> None:
    text = _read("DATA_DICTIONARY.md")
    ddl = "\n".join(p.read_text("utf-8") for p in sorted((SQL / "staging").glob("*.sql")))
    staging_tables = set(re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?\{\{staging\}\}\.(\w+)", ddl))
    assert staging_tables
    for table in sorted(staging_tables | set(WAREHOUSE_TABLES)):
        assert f"### `{table}`" in text, table


def test_dimensional_model_lists_every_warehouse_table() -> None:
    text = _read("DIMENSIONAL_MODEL.md")
    for table in WAREHOUSE_TABLES:
        assert f"`{table}`" in text, table


def test_every_kpi_view_and_column_is_documented() -> None:
    """The committed report shows what the database returns: CI compares the two."""
    text = _read("KPIS.md")
    sections = _read("reports/kpi_report_synthetic.md").split("\n## ")[1:]
    views = [section.split("`")[1] for section in sections]
    script = (SQL / "warehouse" / "04_kpi_views.sql").read_text(encoding="utf-8")
    assert views == re.findall(r"VIEW \{\{warehouse\}\}\.(kpi_\w+) AS", script)
    assert views == list(KPI_VIEWS)
    for view, section in zip(views, sections, strict=True):
        table = [line.strip("| ") for line in section.splitlines() if line.startswith("|")]
        overview = view == "kpi_overview"  # one KPI per line
        columns = [row.split(" | ")[0] for row in table[2:]] if overview else table[0].split(" | ")
        missing = [name for name in (view, *columns) if f"`{name}`" not in text]
        assert not missing, f"{view}: {missing}"


def test_data_quality_doc_matches_catalogue_size() -> None:
    assert f"Catalogue ({len(all_checks())} checks)" in _read("DATA_QUALITY.md")


def test_every_document_states_the_right_number_of_checks() -> None:
    paths = [*DOCS.glob("*.md"), DOCS.parent / "README.md"]
    claims = {
        (path.name, int(number))
        for path in paths
        for number in re.findall(
            r"\b(\d+) (?:automated |data-quality )?checks\b", path.read_text("utf-8")
        )
    }
    assert {name for name, _ in claims} >= {"README.md", "DATA_ENGINEERING.md", "DATA_QUALITY.md"}
    assert {number for _, number in claims} == {len(all_checks())}, claims


def test_committed_reports_are_labelled_synthetic() -> None:
    reports = sorted((DOCS / "reports").glob("*.md"))
    reports = [path for path in reports if path.name != "README.md"]
    assert len(reports) == 6
    for path in reports:
        assert path.stem.endswith("_synthetic"), path.name
        assert "SYNTHETIC" in path.read_text(encoding="utf-8"), path.name


NUMBER = re.compile(r"\d{4}-\d\d-\d\d|\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[str]:
    return [number.rstrip(",").replace(",", "") for number in NUMBER.findall(text)]


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _kpi_views() -> dict[str, dict[str, dict[str, str]]]:
    """The committed KPI report as view -> name of the row -> column -> value."""
    views: dict[str, dict[str, dict[str, str]]] = {}
    for section in _read("reports/kpi_report_synthetic.md").split("\n## ")[1:]:
        header, _, *rows = [_cells(line) for line in section.splitlines() if line.startswith("|")]
        view = section.split("`")[1]
        if view == "kpi_overview":  # one KPI per line
            views[view] = {"": {row[0]: row[1] for row in rows}}
        else:
            name = header.index("delivery_result") if "delivery_result" in header else 0
            views[view] = {row[name]: dict(zip(header, row, strict=True)) for row in rows}
            assert len(views[view]) == len(rows) or view == "kpi_by_route"  # two names per row
    return views


def test_management_insights_only_state_numbers_of_their_sources() -> None:
    report = _read("reports/management_insights_synthetic.md")
    views = _kpi_views()
    eda = " ".join(
        ": ".join(_cells(line)) if line.startswith("|") else line
        for name in ("report", "insights")
        for line in _read(f"reports/eda_{name}_synthetic.md").splitlines()
    )
    model = DOCS.parent / "powerbi/olist.SemanticModel/definition/tables/KPIs.tmdl"
    measures = set(re.findall(r"^\tmeasure '?(.+?)'? =", model.read_text("utf-8"), re.MULTILINE))

    figures, rest = report.split("\n## Verified figures\n")[1].split("\n## Hypotheses to test\n")
    rows = [_cells(line) for line in figures.splitlines() if line.startswith("| ")]
    rows = [row for row in rows if row[0] != "Figure"]
    assert len(rows) > 25
    verified = set()
    for figure, value, group, source, measure in rows:
        assert measure == "none" or measure in measures, figure
        quotes = re.findall(r"`([^`]+)`", source)
        found = []  # for each quote, the numbers it stands for
        for quote in quotes:
            reference = re.fullmatch(r"(kpi_\w+)(?:\[(.+)\])?\.(\w+)", quote)
            if reference is None:
                assert re.search(rf"(?<![\w.,]){re.escape(quote)}(?!\w|[.,]\d)", eda), quote
                found.append(_numbers(quote))
                continue
            view, key, column = reference[1], reference[2] or "", reference[3]
            found.append([views[view][key][column]])
            if quote == quotes[0] and figure.startswith(("Lowest", "Highest")):
                values = [
                    float(row[column])
                    for row in views[view].values()
                    if column != "on_time_pct" or int(row["delivered_orders"]) >= 10
                ]
                extreme = min if figure.startswith("Lowest") else max
                assert float(views[view][key][column]) == extreme(values), figure
                assert ":" not in figure or figure.endswith(f": {key}"), figure
        assert _numbers(value)[0] in found[0], figure
        assert _numbers(group)[0] in found[-1], figure
        verified |= {_numbers(value)[0], _numbers(group)[0]}

    # The report repeats these results of the statistical tests in words.
    for result in (
        "No clear difference between the reviews of late and other orders",
        "No seller is clearly less punctual than the others",
        "No clear difference in punctuality between states",
    ):
        assert f"### {result}" in eda, result

    # The text repeats figures of the tables and adds none.
    summary = report.split("\n## Summary\n")[1].split("\n## ")[0]
    stated = set(_numbers(summary + rest.split("\n## ")[0]))
    assert stated
    assert stated <= verified, stated - verified
