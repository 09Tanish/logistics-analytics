"""The dashboard without a database: settings, page assembly and the page in a real browser."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from base64 import b64encode
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

import kpi_model
from helpers import ROOT, load_ci_script
from olist_analytics import dashboard
from olist_analytics.config import Settings, load_settings
from olist_analytics.dashboard import build_page, write_files
from olist_analytics.kpi_export import ExportError, _database_name, _json_value, bi_settings

SOURCE = ROOT / "dashboard"
SECRET = "bi-" + "s3cret-value"  # built at runtime; not a real credential
verify_dashboard = load_ci_script("verify_dashboard")


@pytest.fixture
def export(dashboard_export: dict[str, Any]) -> dict[str, Any]:
    copied: dict[str, Any] = json.loads(json.dumps(dashboard_export))
    return copied


def _page(export: dict[str, Any]) -> str:
    return build_page(SOURCE, json.dumps(export, separators=(",", ":")))


# ---------------------------------------------------------------- export
@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    env = {"OLIST_DB_PASSWORD": "app-" + "pw-value", "OLIST_DB_USER": "olist_app"}
    loaded = load_settings(env_file=tmp_path / "missing.env", environ=env, project_root=tmp_path)
    return replace(loaded, project_root=tmp_path)


def test_read_only_settings_change_nothing_but_the_account(settings: Settings) -> None:
    found = bi_settings(settings, environ={"OLIST_DB_BI_PASSWORD": SECRET})
    assert found == replace(settings, db=replace(settings.db, user="olist_bi", password=SECRET))
    assert SECRET not in repr(found)


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        ({}, "OLIST_DB_BI_PASSWORD is not set"),
        ({"OLIST_DB_BI_PASSWORD": "change_me"}, "OLIST_DB_BI_PASSWORD is not set"),
        ({"OLIST_DB_BI_PASSWORD": SECRET, "OLIST_DB_BI_USER": "olist_app"}, "must differ"),
    ],
)
def test_the_export_needs_a_separate_read_only_account(
    settings: Settings, environ: dict[str, str], message: str
) -> None:
    with pytest.raises(ExportError, match=message):
        bi_settings(settings, environ=environ)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (date(2017, 1, 3), '"2017-01-03"'),
        (Decimal("354118.22"), "354118.22"),
        (Decimal("5.40"), "5.4"),
        (Decimal("1250"), "1250"),
        (400, "400"),
        ("SP", '"SP"'),
        (None, "null"),
    ],
)
def test_values_in_the_data_file(value: object, expected: str) -> None:
    assert json.dumps(_json_value(value)) == expected


@pytest.mark.parametrize(
    ("version", "name"), [("8.0.46", "MySQL 8.0"), ("8.0.11-TiDB-v8.5.8", "TiDB 8.5")]
)
def test_database_name_on_the_page(version: str, name: str) -> None:
    assert _database_name(version) == name


# ---------------------------------------------------------------- page assembly
def test_the_page_allows_only_its_own_style_and_script(export: dict[str, Any]) -> None:
    page = _page(export)
    policy = re.search(r'http-equiv="Content-Security-Policy" content="(.+?)"', page)
    assert policy is not None
    rules = dict(rule.split(" ", 1) for rule in policy[1].split("; "))
    for name in ("style", "script"):
        content = re.findall(rf"<{name}>(.*?)</{name}>", page, re.DOTALL)
        assert len(content) == 1
        digest = b64encode(hashlib.sha256(content[0].encode()).digest()).decode()
        assert rules.pop(f"{name}-src") == f"'sha256-{digest}'"
    assert rules == {
        "default-src": "'none'",
        "img-src": "data:",
        "base-uri": "'none'",
        "form-action": "'none'",
    }


def test_the_page_names_no_other_address_and_never_inserts_html() -> None:
    text = "".join(path.read_text(encoding="utf-8") for path in SOURCE.iterdir())
    project = "https://github.com/09Tanish/logistics-analytics"
    assert set(re.findall(r"https?://[^\s\"'`<>]+", text)) == {
        project,
        f"{project}/blob/HEAD/docs/KPIS.md",
        "http://www.w3.org/2000/svg",  # the name of a format, never loaded
    }
    assert not re.search(r"(inner|outer|insertAdjacent)HTML|document\.write", text)


def test_data_cannot_break_out_of_its_element(export: dict[str, Any]) -> None:
    category = export["kpis"]["kpi_by_category"][0]
    category["category"] = "</script><script>alert(1)</script>{{script}}"
    data = re.search(r'id="data">(.*?)</script>', _page(export), re.DOTALL)
    assert data is not None
    assert json.loads(data[1]) == export


def test_the_last_good_files_stay_if_writing_fails(tmp_path: Path) -> None:
    write_files(tmp_path, {"kpis.json": "good", "index.html": "good"})
    (tmp_path / "index.html.new").mkdir()  # so the second file cannot be written
    with pytest.raises(OSError, match=r"index\.html"):
        write_files(tmp_path, {"kpis.json": "new", "index.html": "new"})
    assert (tmp_path / "kpis.json").read_text() == "good"
    assert (tmp_path / "index.html").read_text() == "good"


def test_the_command_stops_before_connecting_without_the_read_only_account(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("OLIST_DB_PASSWORD", "app-" + "pw-value")
    monkeypatch.setenv("OLIST_DB_BI_PASSWORD", "")

    def never(*args: object) -> None:
        raise AssertionError("must not connect")

    monkeypatch.setattr(dashboard, "export_kpis", never)
    assert dashboard.main(["--output", str(tmp_path / "site")]) == 1
    assert "create_bi_user.example.sql" in capsys.readouterr().err
    assert not (tmp_path / "site").exists()


# ---------------------------------------------------------------- the page in a browser
def _problems(browser: str, folder: Path, page: str, export: dict[str, Any]) -> list[str]:
    path = folder / "index.html"
    path.write_text(page, encoding="utf-8")
    opened = verify_dashboard.open_page(browser, path.as_uri())
    found = verify_dashboard.page_problems(export, *opened)
    assert isinstance(found, list)
    return found


def test_the_page_shows_the_whole_export(
    browser: str, tmp_path: Path, export: dict[str, Any]
) -> None:
    assert _problems(browser, tmp_path, _page(export), export) == []


def test_the_page_copes_with_data_that_the_sample_lacks(
    browser: str, tmp_path: Path, sample_dir: Path, export: dict[str, Any]
) -> None:
    """No warnings, nothing to divide by, unknown names, and text that looks like HTML."""
    export["checks"] = {"total": 156, "passed": 156, "failed": 0, "warnings": 0}
    export["warnings"] = []
    facts = kpi_model.read_sample(sample_dir)
    for order in facts.orders:
        if order["month"] == "2017-04":  # a month without deliveries
            order |= {"status": "shipped", "late_by": None, "delivery_days": None, "stages": None}
        if order["state"] == "SP":
            order["state"] = "unknown"
        if order["late_by"] is None:
            order["scores"] = []
    for item in facts.items:
        if item["category"] == "toys":
            item["category"] = "<b>bold</b></script>"
    export |= kpi_model.export(facts)
    assert _problems(browser, tmp_path, _page(export), export) == []
    page = (tmp_path / "index.html").as_uri()
    opened = verify_dashboard.open_page(browser, f"{page}#from=2017-04&to=2017-04")
    assert verify_dashboard.page_problems(export, *opened, ("2017-04", "2017-04")) == []


@pytest.mark.parametrize(
    ("name", "before", "after", "problem"),
    [
        ("index.html", "Synthetic data.", "", "the notice about synthetic data is missing"),
        ("app.js", "time.slice(0, 5)", "time.slice(3, 8)", "the run time or the check counts"),
        (
            "app.js",
            'chart(monthChart, "trend"',
            'void ("trend"',
            "chart 'trend' is empty",
        ),
        ("app.js", 'column: "orders_pct"', 'column: "orders"', "chart 'status' is wrong"),
        ("app.js", "const TOP = 10;", "const TOP = 9;", "chart 'sellers' is wrong"),
        ("app.js", "last: value })", "last: view.last })", "chart 'status-months' is wrong"),
        (
            "app.js",
            "function drawRoutes() {",
            "function drawRoutes() { no;",
            "the page could not draw routes",
        ),
    ],
)
def test_the_verification_finds_a_mistake_in_the_page(
    browser: str,
    tmp_path: Path,
    export: dict[str, Any],
    name: str,
    before: str,
    after: str,
    problem: str,
) -> None:
    source = shutil.copytree(SOURCE, tmp_path / "dashboard")
    text = (source / name).read_text(encoding="utf-8")
    assert text.count(before) == 1
    (source / name).write_text(text.replace(before, after), encoding="utf-8")
    found = _problems(browser, tmp_path, build_page(source, json.dumps(export)), export)
    assert any(line.startswith(problem) for line in found), found


@pytest.mark.parametrize(
    ("before", "after", "problem"),
    [
        ("349,108,69.1,", "349,108,96.1,", "the headline numbers are wrong"),
        ("349,108,69.1,", "349,109,69.1,", "table 'kpi_overview' is wrong"),
        ('"kpis":{', '"kpis":{,', "the page could not draw the dashboard"),
        # Blocked by the page's own security policy:
        ('"use strict";', '"use strict" ;', "the browser reports: "),
        ("<main hidden>", '<main hidden><img src="https://example.com/">', "the browser reports: "),
    ],
)
def test_the_verification_finds_a_page_that_was_altered(
    browser: str, tmp_path: Path, export: dict[str, Any], before: str, after: str, problem: str
) -> None:
    page = _page(export)
    assert page.count(before) == 1
    found = _problems(browser, tmp_path, page.replace(before, after), export)
    assert any(line.startswith(problem) for line in found), found


def test_the_verification_compares_the_data_with_the_committed_reports(
    export: dict[str, Any],
) -> None:
    assert verify_dashboard.data_problems(export) == []
    export["dataset"] = "original Olist data"
    export["checks"] = {**export["checks"], "total": 155}
    export["warnings"] = export["warnings"][1:]
    export["kpis"]["kpi_by_seller"][0]["orders"] += 1
    export["kpis"]["kpi_by_road"] = export["kpis"].pop("kpi_by_route")
    assert [line.rsplit(": ")[1] for line in verify_dashboard.data_problems(export)] == [
        "dataset",
        "checks",
        "warnings",
        "the SYNTHETIC label",
        "kpi_by_route",
        "kpi_by_seller",
        "kpi_by_road",
    ]


@pytest.mark.parametrize(
    ("part", "change", "problem"),
    [
        ("ranges", lambda t: t["kpi_by_seller"]["rows"].pop("2017-02/2017-05"), "wrong ranges"),
        (
            "ranges",
            lambda t: t["kpi_by_route"]["rows"].update({"2017-01/2018-08": []}),
            "wrong ranges of months: kpi_by_route",
        ),
        (
            "ranges",
            lambda t: t["kpi_overview"]["rows"]["2017-02/2017-05"][0].__setitem__(4, 99),
            "kpi_overview for 2017-02/2017-05 does not match its detail_orders",
        ),
        (
            "details",
            lambda t: t["detail_items"]["rows"].pop(),
            "does not match its detail_items",
        ),
        (
            "details",
            lambda t: t["detail_payments"]["rows"][7].__setitem__(-1, 0.01),
            "does not match its detail_payments",
        ),
    ],
)
def test_the_verification_adds_up_the_details_of_every_range(
    export: dict[str, Any], part: str, change: Callable[[dict[str, Any]], object], problem: str
) -> None:
    change(export[part])
    found = verify_dashboard.data_problems(export)
    assert any(problem in line for line in found), found


# ---------------------------------------------------------------- the public page
class Website(ThreadingHTTPServer):
    """Stands in for GitHub Pages: every request for ``kpis.json`` moves to the next version."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Answer)
        self.address = f"http://localhost:{self.server_port}/project/"
        self.versions: list[dict[str, str]] = []
        self.shown: dict[str, str] = {}
        self.requested: set[str] = set()


class _Answer(BaseHTTPRequestHandler):
    server: Website

    def do_GET(self) -> None:
        site, name = self.server, self.path.removeprefix("/project/")
        site.requested.add(name)
        if name == "kpis.json" and site.versions:
            site.shown = site.versions.pop(0)
        self.send_response(200 if name in site.shown else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(site.shown.get(name, "").encode())

    def log_message(self, *args: object) -> None: ...


@pytest.fixture
def website() -> Iterator[Website]:
    with Website() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


def _site(export: dict[str, Any]) -> dict[str, str]:
    return {"kpis.json": json.dumps(export), "": _page(export)}


def _verify(website: Website, since: str) -> int:
    code = verify_dashboard.main([website.address, "--since", since, "--label", "Public page"])
    assert isinstance(code, int)
    return code


def test_the_check_waits_until_the_new_page_is_public(
    browser: str,
    website: Website,
    export: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(verify_dashboard, "PATIENCE", 20)
    monkeypatch.setattr(verify_dashboard, "PAUSE", 0)
    old = _site({**export, "run_finished_at_utc": "2026-01-01T03:04:05Z"})
    new = _site(export)
    # Nothing there, the last page, the new data beside the last page, the new page.
    website.versions = [{}, old, {**old, "kpis.json": new["kpis.json"]}, new]
    assert _verify(website, export["run_finished_at_utc"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(":")[1] for line in lines] == [
        " not yet (HTTPError",
        " not yet (it shows an older pipeline run, finished 2026-01-01T03",
        " not yet (all months",
        " the dashboard shows 10 KPI views and the results of 156 checks, equal to the "
        "committed reports (synthetic data)",
    ]
    assert website.requested == {"kpis.json", ""}


@pytest.mark.parametrize(
    ("page", "since", "code", "problem"),
    [
        ("good", "2026-01-02T03:04:06Z", 1, "older pipeline run"),
        ("altered", "2026-01-02T03:04:05Z", 1, "the headline numbers are wrong"),
        ("other data", "2026-01-02T03:04:05Z", 1, "differs from the committed reports: checks"),
        ("missing", "2026-01-02T03:04:05Z", 2, "HTTPError"),
    ],
)
def test_the_check_of_the_public_page_gives_up(
    browser: str,
    website: Website,
    export: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    page: str,
    since: str,
    code: int,
    problem: str,
) -> None:
    monkeypatch.setattr(verify_dashboard, "PATIENCE", 0)
    good = _site(export)
    altered = {**good, "": good[""].replace("349,108,69.1,", "349,108,96.1,")}
    other = _site({**export, "checks": {**export["checks"], "total": 155}})
    sites = {"good": good, "altered": altered, "other data": other, "missing": {}}
    website.versions = [sites[page]]
    assert _verify(website, since) == code
    assert problem in capsys.readouterr().err


def test_the_check_of_a_folder_does_not_wait(
    browser: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delattr(verify_dashboard.time, "sleep")
    assert verify_dashboard.main([str(tmp_path)]) == 2


def test_the_check_needs_to_know_which_run_to_expect(website: Website) -> None:
    with pytest.raises(SystemExit, match="2"):  # the workflow passed on an empty value
        _verify(website, "")
