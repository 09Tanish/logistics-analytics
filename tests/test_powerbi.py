"""The Power BI project and the scripts that test it, without Power BI Desktop.

.github/workflows/powerbi.yml opens the project in the real Power BI Desktop.
"""

from __future__ import annotations

import copy
import json
import re
import sys
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest

from powerbi_sample import build_sample

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts" / "ci" / "powerbi"
sys.path.insert(0, str(SCRIPTS))  # the scripts import each other by name

import export_sample  # noqa: E402
import inline_sample  # noqa: E402
import interactions  # noqa: E402
import recalculate as again  # noqa: E402
import validate  # noqa: E402
from recalculate import Filter  # noqa: E402

from olist_analytics.kpi_export import ExportError  # noqa: E402

PROJECT = ROOT / "powerbi"
MODEL = PROJECT / "olist.SemanticModel" / "definition"
REPORT = PROJECT / "olist.Report"
PAGES = REPORT / "definition" / "pages"
PAGE_ORDER = ["executive", "logistics", "customers", "sellers", "about"]
HEADER_HEIGHT = 108
LATE = "#f47230"

BARS = {
    "barChart",
    "clusteredBarChart",
    "columnChart",
    "clusteredColumnChart",
    "hundredPercentStackedBarChart",
    "hundredPercentStackedColumnChart",
}
CHARTS = BARS | {
    "lineChart",
    "areaChart",
    "stackedAreaChart",
    "scatterChart",
    "donutChart",
    "pieChart",
    "treemap",
    "funnel",
    "tableEx",
    "pivotTable",
}
# Maps send places to online services; combined charts have two axes.
FORBIDDEN = {
    "map",
    "filledMap",
    "azureMap",
    "shapeMap",
    "lineStackedColumnComboChart",
    "lineClusteredColumnComboChart",
}


# ------------------------------------------------------------------ reading the project
def _name(text: str) -> str:
    return text[1:-1].replace("''", "'") if text.startswith("'") else text


def _tables() -> dict[str, dict[str, dict[str, str]]]:
    """Columns and measures of every table, with the text of each."""
    tables = {}
    for path in sorted((MODEL / "tables").glob("*.tmdl")):
        text = path.read_text(encoding="utf-8")
        table = re.search(r"^table ('(?:[^']|'')+'|\S+)$", text, flags=re.M)
        assert table, path.name
        parts = re.split(
            r"^((?:\t///.*\n)*)\t(column|measure|partition) ('(?:[^']|'')+'|[^\s=]+)",
            text,
            flags=re.M,
        )
        found: dict[str, dict[str, str]] = {"column": {}, "measure": {}, "partition": {}}
        for comment, kind, name, body in zip(
            parts[1::4], parts[2::4], parts[3::4], parts[4::4], strict=True
        ):
            assert _name(name) not in found[kind], name
            found[kind][_name(name)] = comment + body
        tables[_name(table[1])] = found
    return tables


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _visuals(page: str) -> dict[str, dict[str, Any]]:
    return {p.parent.name: _json(p) for p in sorted(PAGES.glob(f"{page}/visuals/*/visual.json"))}


ALL_VISUALS = [
    pytest.param(page, name, visual, id=f"{page}-{name}")
    for page in PAGE_ORDER
    for name, visual in _visuals(page).items()
]


def _literal(value: Any) -> Any:
    """``'text'``, ``12D`` or ``true`` inside a property."""
    text = value["expr"]["Literal"]["Value"]
    if text.startswith("'"):
        return text[1:-1].replace("''", "'")
    if text in {"true", "false"}:
        return text == "true"
    return float(text.rstrip("DLM"))


def _property(objects: dict[str, Any], group: str, name: str) -> Any:
    for item in objects.get(group, []):
        if name in item["properties"]:
            return _literal(item["properties"][name])
    return None


def _title(visual: dict[str, Any]) -> str | None:
    objects = visual["visual"].get("visualContainerObjects", {})
    return _property(objects, "title", "text") if _property(objects, "title", "show") else None


def _fields(node: Any, sources: dict[str, str] | None = None) -> Iterator[tuple[str, str, str]]:
    """Every (kind, table, field) that a visual or a filter refers to."""
    sources = dict(sources or {})
    if isinstance(node, dict):
        for source in node.get("From", []):
            if "Entity" in source:
                sources[source["Name"]] = source["Entity"]
        for kind in ("Column", "Measure"):
            if isinstance(node.get(kind), dict) and "Property" in node[kind]:
                origin = node[kind]["Expression"]["SourceRef"]
                table = origin.get("Entity") or sources[origin["Source"]]
                yield kind.lower(), table, node[kind]["Property"]
        for value in node.values():
            yield from _fields(value, sources)
    elif isinstance(node, list):
        for value in node:
            yield from _fields(value, sources)


def _roles(visual: dict[str, Any]) -> dict[str, list[str]]:
    """The names of the fields in every role, such as ``KPIs.Orders``."""
    state = visual["visual"].get("query", {}).get("queryState", {})
    return {role: [p["queryRef"] for p in x["projections"]] for role, x in state.items()}


# ------------------------------------------------------------------ project files
def test_every_file_is_text_and_holds_no_data_secret_or_private_path() -> None:
    names = {p.relative_to(PROJECT).as_posix() for p in PROJECT.rglob("*") if p.is_file()}
    names = {name for name in names if "/.pbi/" not in name}  # local, ignored by Git
    assert {Path(name).suffix for name in names} <= {
        ".md",
        ".json",
        ".tmdl",
        ".pbip",
        ".pbir",
        ".pbism",
    }
    for name in sorted(names):
        text = (PROJECT / name).read_text(encoding="utf-8")
        assert not re.search(r"(password|pwd|user ?id|uid)\s*=\s*[^\s,\]]", text, re.I), name
        if name.endswith(".md"):
            continue
        assert not re.search(r"[A-Za-z]:\\\\?\w|/home/|/Users/|\\\\Users", text), name
        for host in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text):
            assert host == "127.0.0.1", name
        assert not re.search(r"\.(com|net|org|io|cloud)(:\d+)?\"", text), name


def test_only_one_function_reads_the_server() -> None:
    text = (MODEL / "expressions.tmdl").read_text(encoding="utf-8")
    assert re.search(r"^expression 'MySQL server' = \"127\.0\.0\.1:3306\" ", text, flags=re.M)
    assert re.search(r"^expression 'Warehouse schema' = \"olist_warehouse\" ", text, flags=re.M)
    assert re.findall(r"\b\w+\.Databases?\(", text) == ["MySQL.Database("]
    assert "Value.NativeQuery" not in text
    assert "Query =" not in text
    for name, table in _tables().items():
        (body,) = table["partition"].values()
        assert re.search(r"^\t\tmode: import$", body, flags=re.M), name
        assert not re.search(r"\.Databases?\(|Web\.|File\.|Folder\.|Binary\.|FromRows", body), name
        if name not in {"KPIs", "Data source"}:
            assert '#"Warehouse table"("' in body, name
            assert "#table(" not in body, name


def test_the_model_imports_exactly_what_the_sample_exports() -> None:
    text = "".join(body for table in _tables().values() for body in table["partition"].values())
    used = set(re.findall(r'#"Warehouse table"\("(\w+)"\)', text))
    assert used == set(export_sample.MODEL_TABLES)


# ------------------------------------------------------------------ semantic model
def test_model_has_the_expected_tables_and_columns() -> None:
    tables = _tables()
    assert set(tables) == {*validate.TABLES, validate.MEASURE_TABLE}
    model = again.build_model(build_sample(ROOT))
    for name in validate.TABLES:
        wanted = {c[len(name) + 1 : -1] for c in model.table(name)[0] if c.startswith(f"{name}[")}
        assert wanted <= set(tables[name]["column"]), name
    for name, table in tables.items():
        for column, body in table["column"].items():
            assert "\n\t\tsummarizeBy: none" in body, f"{name}[{column}]"
    text = (MODEL / "tables" / "Date.tmdl").read_text(encoding="utf-8")
    assert "\n\tdataCategory: Time\n" in text
    assert "\n\t\tisKey\n" in tables["Date"]["column"]["Date"]


def test_relationships_are_exactly_the_expected_ones() -> None:
    text = (MODEL / "relationships.tmdl").read_text(encoding="utf-8")
    field = r"('(?:[^']|'')+'|[^\s.]+)\.('(?:[^']|'')+'|\S+)"
    pairs = [
        (f"{_name(a)}[{_name(b)}]", f"{_name(c)}[{_name(d)}]")
        for a, b, c, d in re.findall(rf"\tfromColumn: {field}\n\ttoColumn: {field}\n", text + "\n")
    ]
    assert len(pairs) == len(re.findall(r"^relationship ", text, flags=re.M))
    assert sorted(pairs) == sorted(validate.RELATIONSHIPS)
    # Without these lines a relationship is many-to-one, single direction and active.
    options = re.findall(r"^\t(\w+)(?:: (.+))?$", text, flags=re.M)
    allowed = {
        ("fromCardinality", "many"),
        ("toCardinality", "one"),
        ("crossFilteringBehavior", "oneDirection"),
        ("isActive", ""),
    }
    assert {(k, v) for k, v in options if k not in {"fromColumn", "toColumn"}} <= allowed


def test_no_automatic_date_tables_and_no_hidden_errors() -> None:
    text = (MODEL / "model.tmdl").read_text(encoding="utf-8")
    assert "annotation __PBI_TimeIntelligenceEnabled = 0" in text
    assert "discourageImplicitMeasures" in text
    assert "returnErrorValuesAsNull" not in text  # a failed value must stop the refresh


def test_every_measure_is_expected_described_and_documented() -> None:
    measures = _tables()[validate.MEASURE_TABLE]["measure"]
    assert set(measures) == set(again.MEASURES)
    listed = re.findall(
        r"^\| `?([^|`]+?)`? \|", (PROJECT / "measures.md").read_text(encoding="utf-8"), flags=re.M
    )
    assert set(measures) <= set(listed)
    for name, body in measures.items():
        assert body.startswith("\t///"), name
        assert "\n\t\tdisplayFolder: " in body, name
        if name != again.ALWAYS_THERE:
            shown = re.search(r"\n\t\tformatString: (.+)", body)
            assert shown, name
            assert ("%" in shown[1]) == ("%" in name), name


# ------------------------------------------------------------------ pages
def test_pages_match_their_folders() -> None:
    pages = _json(PAGES / "pages.json")
    assert pages["pageOrder"] == PAGE_ORDER
    assert pages["activePageName"] == PAGE_ORDER[0]
    assert sorted(p.name for p in PAGES.iterdir() if p.is_dir()) == sorted(PAGE_ORDER)
    shown = []
    for name in PAGE_ORDER:
        page = _json(PAGES / name / "page.json")
        assert page["name"] == name
        assert (page["width"], page["height"]) == (1280, 720)
        shown.append(page["displayName"])
    assert len(set(shown)) == len(PAGE_ORDER)


def test_report_uses_files_that_exist() -> None:
    assert _json(PROJECT / "olist.pbip")["artifacts"] == [{"report": {"path": "olist.Report"}}]
    link = _json(REPORT / "definition.pbir")["datasetReference"]
    assert link == {"byPath": {"path": "../olist.SemanticModel"}}
    for package in _json(REPORT / "definition" / "report.json").get("resourcePackages", []):
        if package["type"] != "SharedResources":
            for item in package["items"]:
                path = REPORT / "StaticResources" / package["name"] / item["path"]
                assert path.is_file(), item["path"]


@pytest.mark.parametrize("page", PAGE_ORDER)
def test_every_page_has_the_same_header(page: str) -> None:
    visuals, first = _visuals(page), _visuals(PAGE_ORDER[0])
    kinds = {
        "title": "textbox",
        "navigation": "pageNavigator",
        "dataset": "cardVisual",
        "filter_date": "slicer",
        "filter_state": "slicer",
    }
    for name, kind in kinds.items():
        assert visuals[name]["visual"]["visualType"] == kind
        place = {k: visuals[name]["position"][k] for k in ("x", "y", "width", "height")}
        assert place == {k: first[name]["position"][k] for k in place}
        assert place["y"] + place["height"] <= HEADER_HEIGHT
    fields = {name: list(_fields(visuals[name])) for name in kinds}
    assert ("measure", "KPIs", "Dataset label") in fields["dataset"]
    assert ("column", "Date", "Date") in fields["filter_date"]
    assert ("column", "Customer", "Customer state") in fields["filter_state"]
    for name in ("filter_date", "filter_state"):  # a choice stays when the page changes
        group = visuals[name]["visual"]["syncGroup"]
        assert group == first[name]["visual"]["syncGroup"]
        assert group["filterChanges"] is True
    below = [v for v in visuals.values() if v["position"]["y"] >= HEADER_HEIGHT]
    assert 0 < len(below) <= 9


@pytest.mark.parametrize("page", PAGE_ORDER)
def test_visuals_do_not_overlap_or_leave_the_page(page: str) -> None:
    boxes = {}
    for name, visual in _visuals(page).items():
        p = visual["position"]
        box = (p["x"], p["y"], p["x"] + p["width"], p["y"] + p["height"])
        assert min(box) >= 0, name
        assert box[2] <= 1280, name
        assert box[3] <= 720, name
        boxes[name] = box
    for (name, a), (other, b) in combinations(boxes.items(), 2):
        apart = a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
        assert apart, f"{name} overlaps {other}"


@pytest.mark.parametrize(("page", "name", "visual"), ALL_VISUALS)
def test_visual_is_complete_and_honest(page: str, name: str, visual: dict[str, Any]) -> None:
    tables, kind, roles = _tables(), visual["visual"]["visualType"], _roles(visual)
    assert visual["name"] == name
    assert kind not in FORBIDDEN
    assert "Y2" not in roles  # a second axis
    for field_kind, table, field in _fields(visual):
        assert field in tables[table][field_kind], f"{table}[{field}] does not exist"
    for selector in re.findall(r'"metadata": "([^"]+)"', json.dumps(visual)):
        assert selector in {ref for refs in roles.values() for ref in refs}, selector

    title = _title(visual)
    objects = visual["visual"].get("visualContainerObjects", {})
    assert title or _property(objects, "general", "altText")
    if kind in CHARTS:
        assert title
    settings = visual["visual"].get("objects", {})
    if kind in BARS:
        assert _property(settings, "valueAxis", "start") == 0
        axis = " ".join(roles["Category"])
        if re.search(r"Seller\.|state", axis):  # a ranking needs enough deliveries
            assert "KPIs.On-time %" not in {ref for refs in roles.values() for ref in refs}
    for item in settings.get("dataPoint", []):
        selector = item.get("selector", {}).get("metadata")
        if selector in {"KPIs.Late orders", "KPIs.Late %"} and "fill" in item["properties"]:
            assert _literal(item["properties"]["fill"]["solid"]["color"]).lower() == LATE


# ------------------------------------------------------------------ scripts: sample
@pytest.fixture(scope="module")
def sample() -> dict[str, Any]:
    return build_sample(ROOT)


@pytest.fixture(scope="module")
def model(sample: dict[str, Any]) -> again.Model:
    return again.build_model(sample)


def test_export_names_the_types_and_keeps_every_digit() -> None:
    assert export_sample.column_type("tinyint", "tinyint(1)") == "flag"
    assert export_sample.column_type("tinyint", "tinyint unsigned") == "int"
    assert export_sample.column_type("bigint", "bigint") == "int"
    assert export_sample.column_type("char", "char(32)") == "text"
    assert export_sample.column_type("decimal", "decimal(12,2)") == "decimal"
    with pytest.raises(ExportError, match="blob"):
        export_sample.column_type("blob", "blob")
    assert export_sample.json_value(Decimal("0.10")) == "0.10"
    assert export_sample.json_value(datetime(2017, 1, 3, 4, 5, 6)) == "2017-01-03T04:05:06"
    assert export_sample.json_value(date(2017, 1, 3)) == "2017-01-03"
    assert export_sample.json_value(None) is None


def test_scripts_refuse_data_that_is_not_synthetic(
    tmp_path: Path, sample: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    class Settings:
        warehouse_schema = "olist_warehouse"

    with pytest.raises(ExportError, match="not a olist_test schema"):
        export_sample.export(None, None, Settings())  # type: ignore[arg-type]
    original = tmp_path / "sample.json"
    original.write_text(json.dumps(sample | {"dataset": "Original Olist data"}), encoding="utf-8")
    assert validate.main(["queries", str(original), str(tmp_path / "queries.json")]) == 2
    assert inline_sample.main([str(original), str(tmp_path / "copy")]) == 2
    assert capsys.readouterr().err.count("does not hold the synthetic sample") == 2
    assert [p.name for p in tmp_path.iterdir()] == ["sample.json"]
    with pytest.raises(validate.ValidationError, match="not a schema of the synthetic"):
        inline_sample.copy_project(sample | {"schema": "olist_warehouse"}, tmp_path / "copy")


def test_values_are_written_in_m() -> None:
    assert inline_sample.m_value(None, "text") == "null"
    assert inline_sample.m_value('a "b"#(lf)\n', "text") == '"a ""b""#(#)(lf)#(lf)"'
    assert inline_sample.m_value("2017-01-03", "date") == "#date(2017, 1, 3)"
    moment = "#datetime(2017, 1, 3, 4, 5, 6)"
    assert inline_sample.m_value("2017-01-03T04:05:06", "datetime") == moment
    assert inline_sample.m_value("1126.03", "decimal") == "1126.03"
    assert inline_sample.m_value(-5, "int") == "-5"


@pytest.mark.parametrize(
    "function",
    [
        "expression 'Warehouse table' =\n\t\t(name) =>\n\n\t\t    Real{name}\n",
        "expression 'Warehouse table' = (name) => Real{name}\n",
        "expression 'Warehouse table' = ```\n\t\t(name) =>\n\tReal{name}\n\t\t```\n",
    ],
)
def test_only_the_function_and_the_schema_are_replaced(
    function: str, sample: dict[str, Any]
) -> None:
    before = (
        "/// Server\nexpression 'MySQL server' = \"127.0.0.1:3306\"\n\n"
        "expression 'Warehouse schema' = \"{}\" meta [IsParameterQuery=true]\n\n/// Function\n"
    )
    after = "\tlineageTag: abc\n\n\tannotation PBI_ResultType = Function\n\nexpression Other = 1\n"
    text = before.format("olist_warehouse") + function + after
    changed = inline_sample.replace_expressions(text, sample)
    assert changed.startswith(
        before.format("olist_test_warehouse") + "expression 'Warehouse table'"
    )
    assert changed.endswith("\n\n" + after)
    assert "Real{" not in changed
    assert changed.count(inline_sample.SWITCH) == 1
    for name, table in sample["tables"].items():
        (line,) = re.findall(rf"^\t\t\s+{name} = (#table.+)$", changed, flags=re.M)
        assert line.count("}, {") == len(table["rows"]) - 1
    with pytest.raises(validate.ValidationError, match="once each"):
        inline_sample.replace_expressions(before + after, sample)


def test_the_copy_leaves_the_project_alone(tmp_path: Path, sample: dict[str, Any]) -> None:
    project, target = tmp_path / "powerbi", tmp_path / "copy"
    path = project / inline_sample.EXPRESSIONS
    path.parent.mkdir(parents=True)
    path.write_text(
        "expression 'Warehouse schema' = \"olist_warehouse\"\n\n"
        "expression 'Warehouse table' =\n\t\t(name) => name\n",
        encoding="utf-8",
        newline="\n",
    )
    (project / "olist.pbip").write_text("{}", encoding="utf-8")
    (project / ".pbi").mkdir()
    before = path.read_bytes()
    assert inline_sample.copy_project(sample, target, project) == target / "olist.pbip"
    assert path.read_bytes() == before
    assert (target / inline_sample.EXPRESSIONS).read_bytes() != before
    assert not (target / ".pbi").exists()
    with pytest.raises(validate.ValidationError, match="inside"):
        inline_sample.copy_project(sample, project / "copy", project)
    with pytest.raises(validate.ValidationError, match="exists already"):
        inline_sample.copy_project(sample, target, project)


# ------------------------------------------------------------------ scripts: calculation
def test_the_calculation_gives_every_row_of_the_committed_sql_report(
    sample: dict[str, Any],
) -> None:
    assert validate.check_references(sample) == []


def test_a_wrong_definition_would_be_noticed(sample: dict[str, Any]) -> None:
    changed = copy.deepcopy(sample)
    changed["kpis"]["kpi_by_seller"]["rows"][3][5] = "12.3"
    (problem,) = validate.check_references(changed)
    assert "On-time %" in problem


def test_filters_reach_orders_through_their_rows(model: again.Model) -> None:
    """Checks the rules against the rows themselves, without the functions under test."""
    everything = again.recalculate(model)
    assert everything["Orders"] == len(model.orders) == 400
    bare = [o for o in model.orders if not model.details("Items", o)]
    assert everything["Orders with items"] == 400 - len(bare) < 400
    status = bare[0]["Orders[Order status]"]
    kept = again.recalculate(model, [Filter("Orders[Order status]", (status,))])
    assert kept["Orders"] == sum(o["Orders[Order status]"] == status for o in model.orders)

    seller = Filter("Seller[Seller ID]", (model.items[0]["Seller[Seller ID]"],))
    voucher = Filter("Payments[Payment type]", ("voucher",))
    items = [i for i in model.items if seller.keeps(i)]
    values = again.recalculate(model, [seller])
    orders = {i["Items[Order key]"] for i in items}
    assert (values["Items"], values["Orders"], values["Sellers"]) == (len(items), len(orders), 1)
    paid = {p["Payments[Order key]"] for p in model.payments if voucher.keeps(p)}
    values = again.recalculate(model, [seller, voucher])
    assert values["Orders"] == len(orders & paid)
    assert values["Items"] == sum(i["Items[Order key]"] in paid for i in items)
    assert values["Payments"] == sum(
        p["Payments[Order key]"] in orders and voucher.keeps(p) for p in model.payments
    )


def test_seller_and_category_must_match_the_same_item(model: again.Model) -> None:
    by_order: dict[int, list[again.Row]] = {}
    for item in model.items:
        by_order.setdefault(item["Items[Order key]"], []).append(item)
    first, second = next(
        (a, b)
        for items in by_order.values()
        for a, b in combinations(items, 2)
        if a["Seller[Seller ID]"] != b["Seller[Seller ID]"]
        and a["Product[Category]"] != b["Product[Category]"]
    )
    filters = [
        Filter("Orders[Order key]", (first["Items[Order key]"],)),
        Filter("Seller[Seller ID]", (first["Seller[Seller ID]"],)),
        Filter("Product[Category]", (second["Product[Category]"],)),
    ]
    assert again.recalculate(model, filters[:2])["Orders"] == 1
    assert again.recalculate(model, filters)["Orders"] == 0


def _between(first: date, last: date) -> Filter:
    return Filter("Date[Date]", (first, last))


def test_previous_year_needs_the_whole_earlier_period(model: again.Model) -> None:
    assert (model.first_day, model.last_day) == (date(2017, 1, 3), date(2018, 8, 22))

    def orders(first: date, last: date) -> int:
        return sum(first <= o["Orders[Purchase date]"] <= last for o in model.orders)

    march = again.recalculate(model, [_between(date(2018, 3, 1), date(2018, 3, 31))])
    before = orders(date(2017, 3, 1), date(2017, 3, 31))
    assert march["Orders previous year"] == before
    assert march["Orders vs previous year %"] == Fraction(march["Orders"], before) - 1  # type: ignore[arg-type]
    # August 2018 stops on the 22nd, so August 2017 must stop there too.
    august = again.recalculate(model, [Filter("Date[Month]", ("2018-08",))])
    assert august["Orders previous year"] == orders(date(2017, 8, 1), date(2017, 8, 22))
    assert orders(date(2017, 8, 23), date(2017, 8, 31)) > 0
    # 1 and 2 January 2017 are not in the data, so there is no fair comparison.
    for first in (date(2018, 1, 1), date(2017, 6, 1)):
        values = again.recalculate(model, [_between(first, date(2018, 3, 31))])
        assert values["Orders previous year"] is None
        assert values["Item value vs previous year %"] is None
    assert again.recalculate(model)["Orders previous year"] is None


def test_customers_and_few_deliveries(model: again.Model) -> None:
    orders: dict[str, int] = {}
    for order in model.orders:
        orders[order["Orders[Person ID]"]] = orders.get(order["Orders[Person ID]"], 0) + 1
    values = again.recalculate(model)
    assert (values["Customers"], values["First orders"]) == (len(orders), len(orders))
    assert values["Repeat customers"] == sum(n > 1 for n in orders.values()) > 0
    assert values["Repeat orders"] == 400 - len(orders)
    ranked = {
        state: again.recalculate(model, [Filter("Seller[Seller state]", (state,))])
        for state in {s["Seller[Seller state]"] for s in model.sellers}
    }
    few = [v for v in ranked.values() if v["Delivered orders"] < again.FEW_DELIVERIES]  # type: ignore[operator]
    many = [v for v in ranked.values() if v not in few]
    assert all(v["On-time % (10+ deliveries)"] is None for v in few)
    assert all(v["On-time % (10+ deliveries)"] == v["On-time %"] is not None for v in many)


def test_filters_cover_orders_without_items_and_empty_selections(model: again.Model) -> None:
    found = [again.select(model, filters) for filters in validate.filter_sets(model)]
    assert sum(any(not model.details("Items", o) for o in kept.orders) for kept in found) > 20
    assert any(not kept.orders for kept in found)
    pairs = {tuple(f.column for f in fs) for fs in validate.filter_sets(model) if len(fs) == 2}
    assert len(pairs) == 45  # every pair of ten columns


# ------------------------------------------------------------------ scripts: comparison
def _answers(sample: dict[str, Any]) -> dict[str, Any]:
    """What a correct Power BI model would answer."""

    def plain(value: Any) -> Any:
        if isinstance(value, Fraction):
            return Decimal(repr(value.numerator / value.denominator))
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, date):
            return f"{value.isoformat()}T00:00:00"
        return value

    queries = []
    for query in validate.all_queries(sample):
        width = 0 if query.keys == ("#",) else len(query.keys)
        rows = [[*map(plain, k[:width]), *map(plain, v)] for k, v in query.rows.items()]
        queries.append({"id": query.id, "rows": rows, "error": None})
    model = again.build_model(sample)
    ready = {"state": "Ready", "error": ""}
    tables = [
        {
            "name": name,
            "dataCategory": "Time" if name == "Date" else "",
            "partitions": [{"name": name, "mode": "Import", **ready}],
            "columns": [
                {
                    "name": column[len(name) + 1 : -1],
                    "isKey": column == "Date[Date]",
                    "summarizeBy": "None",
                    **ready,
                }
                for column in model.table(name)[0]
                if column.startswith(f"{name}[")
            ],
            "measures": [],
        }
        for name in validate.TABLES
    ]
    measures = [{"name": name, **ready} for name in again.MEASURES]
    tables.append(
        {
            "name": "KPIs",
            "dataCategory": "",
            "partitions": [{"name": "KPIs", "mode": "Import", **ready}],
            "columns": [],
            "measures": measures,
        }
    )
    relationships = [
        {
            "from": many,
            "to": one,
            "fromCardinality": "Many",
            "toCardinality": "One",
            "crossFilter": "OneDirection",
            "active": True,
            "state": "Ready",
        }
        for many, one in validate.RELATIONSHIPS
    ]
    return {"queries": queries, "model": {"tables": tables, "relationships": relationships}}


@pytest.fixture(scope="module")
def answers(sample: dict[str, Any]) -> dict[str, Any]:
    return _answers(sample)


@pytest.fixture(scope="module")
def queries(sample: dict[str, Any]) -> dict[str, validate.Query]:
    return {query.id: query for query in validate.all_queries(sample)}


def test_correct_answers_pass_and_every_kpi_column_is_compared(
    tmp_path: Path, sample: dict[str, Any], answers: dict[str, Any], capsys: Any
) -> None:
    source, results = tmp_path / "sample.json", tmp_path / "results.json"
    source.write_text(json.dumps(sample), encoding="utf-8")
    results.write_text(json.dumps(answers, default=float), encoding="utf-8-sig")
    assert validate.main(["compare", str(source), str(results)]) == 0
    out = capsys.readouterr().out
    assert "view: 10 checks" in out
    assert "DIFFERENT" not in out

    wrong = copy.deepcopy(answers)
    del wrong["queries"][20], wrong["model"]["relationships"][0]
    results.write_text(json.dumps(wrong, default=float), encoding="utf-8")
    assert validate.main(["compare", str(source), str(results)]) == 1
    out, err = capsys.readouterr()
    assert "no answer" in out
    assert "relationships differ" in out
    assert "2 checks found differences" in err


@pytest.mark.parametrize("view", validate.VIEWS)
def test_each_planted_mistake_in_a_view_is_found(
    view: str, answers: dict[str, Any], queries: dict[str, validate.Query]
) -> None:
    query = queries[f"view {view}"]
    (right,) = [a for a in answers["queries"] if a["id"] == query.id]
    assert list(validate.compare_query(query, right)) == []
    width = len(query.keys)
    for column in range(width, width + len(query.names)):  # one wrong value in each column
        wrong = copy.deepcopy(right)
        value = wrong["rows"][0][column]
        wrong["rows"][0][column] = (
            "2016-09-04T00:00:00" if isinstance(value, str) else (value or 0) + 1
        )
        (problem,) = validate.compare_query(query, wrong)
        assert query.names[column - width] in problem
    missing = right | {"rows": right["rows"][1:]}
    assert ["missing" in p for p in validate.compare_query(query, missing)] == [True]
    doubled = right | {"rows": [*right["rows"], right["rows"][0]]}
    assert ["twice" in p for p in validate.compare_query(query, doubled)] == [True]
    if width:
        more = right | {"rows": [*right["rows"], ["other"] * width + right["rows"][0][width:]]}
        assert ["must not" in p for p in validate.compare_query(query, more)] == [True]
    failed = right | {"error": "DAX failed"}
    assert list(validate.compare_query(query, failed)) == ["error: DAX failed"]


def test_planted_mistakes_in_a_table_are_found(
    answers: dict[str, Any], queries: dict[str, validate.Query]
) -> None:
    query = queries["table Items"]
    (right,) = [a for a in answers["queries"] if a["id"] == query.id]
    rows = right["rows"]
    assert list(validate.compare_query(query, right | {"rows": rows[::-1]})) == []
    assert len(list(validate.compare_query(query, right | {"rows": rows[1:]}))) == 2
    assert len(list(validate.compare_query(query, right | {"rows": [*rows, rows[0]]}))) == 2
    other = [[*rows[0][:-1], rows[0][-1] + Decimal("0.01")], *rows[1:]]
    assert len(list(validate.compare_query(query, right | {"rows": other}))) == 2


@pytest.mark.parametrize(
    ("expected", "actual", "kind", "digits", "same"),
    [
        (Decimal("0.123"), Decimal("0.1225"), "ratio", 3, True),  # half up, like MySQL
        (Decimal("0.123"), Decimal("0.12249999999999999"), "ratio", 3, True),  # binary noise
        (Decimal("0.123"), Decimal("0.1224999"), "ratio", 3, False),
        (Decimal("-0.123"), Decimal("-0.1225"), "ratio", 3, True),
        (Fraction(1, 3), Decimal("0.3333333333333333"), "ratio", None, True),
        (Fraction(1, 3), Decimal("0.3333"), "ratio", None, False),  # money keeps four decimals
        (Fraction(0), 0, "ratio", None, True),
        (Fraction(0), None, "ratio", None, False),  # 0% late is not "no deliveries"
        (None, 0, "ratio", None, False),
        (None, None, "ratio", None, True),
        (0, None, "count", None, True),
        (None, 0, "amount", None, True),
        (1, None, "count", None, False),
        (3, Decimal("3.0"), "count", None, True),
        (Decimal("10.10"), Decimal("10.1"), "amount", None, True),
        (Decimal("10.10"), Decimal("10.11"), "amount", None, False),
        (date(2017, 1, 3), "2017-01-03T00:00:00", "date", None, True),
        (date(2017, 1, 3), "2017-01-03T10:00:00", "date", None, False),
        (date(2017, 1, 3), None, "date", None, False),
        ("a", "A", "text", None, False),
        (1, True, "count", None, False),
        (1, "1", "count", None, False),
    ],
)
def test_values_are_compared_strictly(
    expected: Any, actual: Any, kind: str, digits: int | None, same: bool
) -> None:
    assert validate.equal(expected, actual, kind, digits) is same


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m["relationships"][0].update(crossFilter="BothDirections"), "BothDirections"),
        (lambda m: m["relationships"][0].update(active=False), "False"),
        (lambda m: m["relationships"][0].update(fromCardinality="One"), "One"),
        (lambda m: m["tables"][0].update(dataCategory=""), "not marked"),
        (lambda m: m["tables"].append(m["tables"][0] | {"name": "LocalDateTable_1"}), "tables:"),
        (lambda m: m["tables"][4]["columns"][0].update(summarizeBy="Sum"), "summarizeBy Sum"),
        (lambda m: m["tables"][4]["columns"].pop(), "columns are missing"),
        (lambda m: m["tables"][-1]["measures"][0].update(state="SemanticError"), "SemanticError"),
        (lambda m: m["tables"][-1]["measures"].pop(), "measures differ"),
        (lambda m: m["tables"][1]["partitions"][0].update(mode="DirectQuery"), "DirectQuery"),
    ],
)
def test_planted_mistakes_in_the_model_are_found(
    change: Any, message: str, answers: dict[str, Any], model: again.Model
) -> None:
    wrong = copy.deepcopy(answers["model"])
    assert list(validate.compare_model(wrong, model)) == []
    change(wrong)
    problems = list(validate.compare_model(wrong, model))
    assert any(message in problem for problem in problems), problems


# ------------------------------------------------------------------ scripts: clicks
@pytest.mark.parametrize(
    ("value", "form", "text"),
    [
        (400, "#,0", "400"),
        (Decimal("354118.22"), "#,0.00", "354,118.22"),
        (Fraction(241, 349), "0.0%", "69.1%"),
        (Fraction(1, 8), "0.00", "0.13"),
    ],
)
def test_numbers_are_written_like_power_bi(value: Any, form: str, text: str) -> None:
    assert interactions.shown(value, form) == text


def test_every_click_changes_the_cards_and_uses_names_of_the_report(model: again.Model) -> None:
    report = interactions.Report(PROJECT)
    assert set(report.formats) == set(again.MEASURES) - {again.ALWAYS_THERE}
    steps = interactions.build_steps(report, model)
    assert [step["kind"] for step in steps] == ["slicer", "page", "slicer", "page", "slicer", "bar"]
    assert steps[1]["name"] == _json(PAGES / "logistics" / "page.json")["displayName"]
    assert "Page 2 of 5" in steps[1]["expect"]
    assert steps[3]["expect"] == steps[0]["expect"]  # the page's own filter stays behind
    assert "Orders, 400 card" in steps[4]["expect"]
    for step in steps:
        assert len(step["expect"]) >= 5
    known = {
        interactions.alt_text(visual["visual"])
        for page in ("executive", "logistics")
        for visual in _visuals(page).values()
        if "general" in visual["visual"].get("visualContainerObjects", {})
    }
    assert {step["visual"] for step in steps} <= known


# ------------------------------------------------------------------ workflow
def test_the_workflow_is_as_strict_as_ci() -> None:
    folder = ROOT / ".github" / "workflows"
    text = (folder / "powerbi.yml").read_text(encoding="utf-8")
    main = (folder / "ci.yml").read_text(encoding="utf-8")
    assert "\npermissions:\n  contents: read\n\n" in text
    assert text.count("permissions:") == 1
    for word in ("secrets", "pull_request_target", "github.token", "continue-on-error", "|| true"):
        assert word not in text
    assert text.count("actions/checkout@") == text.count("persist-credentials: false") == 2
    actions = set(re.findall(r"uses: (\S+@\S+ # \S+)", text))
    assert len(re.findall(r"uses: ", text)) == len(re.findall(r"uses: \S+@[0-9a-f]{40} # v", text))
    new = {action for action in actions if action not in main}
    assert [action.split("@")[0] for action in new] == ["actions/download-artifact"]
    (image,) = re.findall(r"image: (\S+)", text)
    assert image in main
    assert text.count("timeout-minutes:") == 2
    assert "-PrintImages" not in text  # the pictures are in the artifact, not in the log


def test_the_libraries_for_the_test_are_pinned() -> None:
    text = (SCRIPTS / "desktop.ps1").read_text(encoding="utf-8")
    assert len(re.findall(r'^    "[\w.]+" = "[\d.]+", "[0-9a-f]{64}"$', text, flags=re.M)) == 2
    assert text.count("Invoke-WebRequest") == text.count("Get-FileHash") == 1
    assert inline_sample.SWITCH in text
