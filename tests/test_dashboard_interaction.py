"""What a reader does on the dashboard: choose months, open details, search and save CSV files.

Runs the page in Chrome with the synthetic sample. The expected values come from
``kpi_model``, not from the page or the database.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

import kpi_model
from helpers import ROOT
from olist_analytics.dashboard import build_page

Export = dict[str, Any]
SIZES = {"phone": (360, 740), "tablet": (768, 1024), "laptop": (1100, 700), "desktop": (1600, 900)}


@pytest.fixture(scope="module")
def chrome(browser: str) -> Iterator[Browser]:
    with sync_playwright() as playwright:
        started = playwright.chromium.launch(executable_path=browser)
        yield started
        started.close()


@pytest.fixture(scope="module")
def address(dashboard_export: Export, tmp_path_factory: pytest.TempPathFactory) -> str:
    return _write(tmp_path_factory.mktemp("site"), json.dumps(dashboard_export))


def _write(folder: Path, data: str) -> str:
    path = folder / "index.html"
    path.write_text(build_page(ROOT / "dashboard", data), encoding="utf-8")
    return path.as_uri()


@pytest.fixture
def page(chrome: Browser) -> Iterator[Page]:
    context = chrome.new_context(viewport={"width": 1280, "height": 900})
    opened = context.new_page()
    errors: list[str] = []
    opened.on("console", lambda message: errors.append(message.text))
    opened.on("pageerror", lambda error: errors.append(str(error)))
    yield opened
    context.close()
    assert errors == []


def _overview(export: Export, first: str, last: str) -> dict[str, Any]:
    table = export["ranges"]["kpi_overview"]
    return dict(zip(table["columns"], table["rows"][f"{first}/{last}"][0], strict=True))


def _lines(export: Export, show: str, **filters: Any) -> list[dict[str, Any]]:
    table = export["details"][f"detail_{show}"]
    rows = [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]
    return [row for row in rows if all(row[key] == value for key, value in filters.items())]


def _count(page: Page, lines: list[Any], noun: str) -> None:
    """The open dialog lists as many rows as there are ``lines``."""
    expect(page.locator("dialog .count")).to_have_text(f"{len(lines)} {noun}")
    expect(page.locator("[data-table=details] tbody tr")).to_have_count(len(lines))


# ---------------------------------------------------------------- the period
def test_every_part_follows_the_chosen_months(
    page: Page, address: str, dashboard_export: Export
) -> None:
    page.goto(address)
    tile = page.locator("#tiles [data-column=orders]")
    expect(tile).to_have_text("400")
    page.get_by_label("From").select_option("2017-03")
    page.get_by_label("to", exact=True).select_option("2017-05")
    overview = _overview(dashboard_export, "2017-03", "2017-05")
    expect(tile).to_have_text(str(overview["orders"]))
    expect(page.locator("#tiles [data-column=on_time_pct]")).to_have_text(
        f"{overview['on_time_pct']:.1f}%"
    )
    expect(page.locator("#period")).to_contain_text(f"{overview['orders']} orders")
    page.locator("#trend summary").click()
    expect(page.locator("[data-table=kpi_by_month] tbody tr")).to_have_count(3)
    expect(page.locator("[data-chart=status-months] thead th")).to_have_count(3)
    assert page.url.endswith("#from=2017-03&to=2017-05")
    page.reload()  # the address keeps the choice
    expect(tile).to_have_text(str(overview["orders"]))


def test_months_that_cross_move_together_and_back_undoes_a_choice(page: Page, address: str) -> None:
    page.goto(address)
    first, last = page.locator("#first"), page.locator("#last")
    page.get_by_role("button", name="2017", exact=True).click()
    expect(last).to_have_value("2017-12")
    first.select_option("2018-02")
    expect(last).to_have_value("2018-02")
    last.select_option("2017-06")
    expect(first).to_have_value("2017-06")
    page.go_back()
    expect(last).to_have_value("2018-02")
    page.go_back()
    expect(first).to_have_value("2017-01")
    pressed = page.locator("#quick [aria-pressed=true]")
    expect(pressed).to_have_text("2017")
    page.get_by_role("button", name="Last 3 months").click()
    expect(first).to_have_value("2018-06")
    expect(pressed).to_have_text("Last 3 months")


def test_an_address_that_does_not_fit_shows_all_months(page: Page, address: str) -> None:
    for fragment in ("from=2031-01", "from=2018-02&to=2017-02", "show=secrets", "colour=red"):
        page.goto(f"{address}#{fragment}")
        page.reload()
        expect(page.locator("body > .toast")).to_contain_text("does not fit this data")
        expect(page.locator("#tiles [data-column=orders]")).to_have_text("400")


# ---------------------------------------------------------------- comparisons
def test_states_sellers_and_the_trend_can_be_compared_by_other_kpis(
    page: Page, address: str, dashboard_export: Export
) -> None:
    page.goto(address)
    states = dashboard_export["kpis"]["kpi_by_customer_state"]
    page.locator("#states").get_by_role("radio", name="Late orders").check()
    shown = page.locator("[data-chart=states] .value").all_inner_texts()
    assert [int(text) for text in shown] == sorted((r["late_orders"] for r in states), reverse=True)

    sellers = page.locator("[data-chart=sellers] li")
    expect(sellers).to_have_count(10)
    page.get_by_role("button", name="Show all 25 sellers").click()
    expect(sellers).to_have_count(25)

    page.locator("#trend").get_by_role("radio", name="Late orders").check()
    expect(page.locator("[data-chart=trend] .fill-2")).to_have_count(20)  # late in every month
    page.locator("#trend").get_by_role("radio", name="Delay").check()
    expect(page.locator("[data-chart=trend] .line")).to_have_count(1)


def test_a_chart_says_that_a_period_has_no_deliveries(
    chrome: Browser, sample_dir: Path, dashboard_export: Export, tmp_path: Path
) -> None:

    facts = kpi_model.read_sample(sample_dir)
    for order in facts.orders:
        if order["month"] == "2017-04":
            order |= {"status": "shipped", "late_by": None, "delivery_days": None, "stages": None}
    data = json.dumps({**dashboard_export, **kpi_model.export(facts)})
    page = chrome.new_page()
    page.goto(f"{_write(tmp_path, data)}#from=2017-04&to=2017-04")
    for name in ("trend", "stages"):
        expect(page.locator(f"[data-chart={name}] .nothing")).to_have_text(
            "No deliveries in these months."
        )
    expect(page.locator("#tiles [data-column=on_time_pct]")).to_have_text("–")  # noqa: RUF001
    page.close()


# ---------------------------------------------------------------- details
def test_a_kpi_opens_the_orders_behind_it(
    page: Page, address: str, dashboard_export: Export
) -> None:
    page.goto(address)
    title = page.locator("#details-title")
    page.get_by_role("button", name="Delay").click()
    expect(title).to_have_text("Late orders")
    expect(title).to_be_focused()
    _count(page, _lines(dashboard_export, "orders", is_late=1), "orders")
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_be_hidden()

    bar = page.locator("[data-chart=states] li", has_text="São Paulo (SP)")
    bar.click()
    expect(title).to_have_text("Orders to São Paulo (SP)")
    lines = _lines(dashboard_export, "orders", customer_state="SP")
    _count(page, lines, "orders")
    expect(page.locator("#facts [data-column=orders]")).to_have_text(str(len(lines)))
    page.go_back()  # as on a phone
    expect(page.locator("dialog")).to_be_hidden()

    seller = dashboard_export["kpis"]["kpi_by_seller"][0]["seller_id"]
    page.locator("#sellers summary").click()
    page.locator(f"[data-table=kpi_by_seller] th[title='{seller}'] button").click()
    _count(page, _lines(dashboard_export, "items", seller_id=seller), "items")
    page.get_by_role("button", name="Close").click()

    page.locator("[data-chart=payments] li").first.click()
    _count(page, _lines(dashboard_export, "payments", payment_type="credit_card"), "payments")
    page.get_by_role("button", name="Close").click()
    expect(page.locator("dialog")).to_be_hidden()

    page.locator("[data-chart=status-months] tbody tr").first.locator("td").nth(2).click()
    expect(title).to_have_text("Orders with the status “Delivered” placed in Mar 2017")
    march = _lines(dashboard_export, "orders", order_status="delivered", calendar_month="2017-03")
    _count(page, march, "orders")


def test_charts_work_with_the_keyboard(page: Page, address: str) -> None:
    page.goto(address)
    page.locator("#trend [value=on_time_pct]").focus()
    page.keyboard.press("Tab")
    tooltip = page.locator(".tooltip")
    expect(tooltip).to_contain_text("Jan 2017")
    page.keyboard.press("ArrowRight")
    expect(tooltip).to_contain_text("Feb 2017")
    expect(tooltip).to_contain_text("72.2% on time")
    page.keyboard.press("Enter")
    expect(page.locator("#details-title")).to_have_text("Orders placed in Feb 2017")
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).to_be_hidden()
    expect(tooltip).to_contain_text("Feb 2017")  # back where it was opened


def test_the_first_tap_reads_and_the_second_opens(chrome: Browser, address: str) -> None:
    context = chrome.new_context(viewport={"width": 390, "height": 800}, has_touch=True)
    page = context.new_page()
    page.goto(address)
    bar = page.locator("[data-chart=states] li").first
    bar.tap()
    expect(page.locator(".tooltip")).to_contain_text("Tap again for the details")
    expect(page.locator("dialog")).to_be_hidden()
    bar.tap()
    expect(page.locator("dialog")).to_be_visible()
    context.close()


def test_details_can_be_filtered_searched_and_emptied(
    page: Page, address: str, dashboard_export: Export
) -> None:
    page.goto(f"{address}#show=orders&customer_state=SP")
    dialog = page.locator("dialog")
    dialog.get_by_label("Delivery").select_option("Late")
    late = _lines(dashboard_export, "orders", customer_state="SP", is_late=1)
    _count(page, late, "orders")
    expect(page.locator("#details-title")).to_have_text("Late orders to São Paulo (SP)")
    dialog.get_by_label("Status").select_option("Canceled")
    expect(dialog.locator("[data-table=details] .nothing")).to_have_text(
        "No orders match this choice."
    )
    expect(dialog.locator("[data-chart=details] .nothing")).to_be_visible()
    expect(dialog.get_by_role("button", name="Download CSV")).to_be_disabled()
    dialog.get_by_label("Status").select_option("All")
    dialog.get_by_role("searchbox").fill(late[0]["order_id"][:12])
    expect(page.locator("[data-table=details] tbody tr")).to_have_count(1)
    expect(dialog.locator(".count")).to_have_text(f"1 of {len(late)} orders")
    dialog.get_by_role("searchbox").fill("nowhere")
    expect(dialog.locator("[data-table=details] .nothing")).to_have_text(
        "No orders match this search."
    )


def test_tables_sort_by_a_heading_and_find_names_without_accents(page: Page, address: str) -> None:
    page.goto(address)
    routes = page.locator("[data-table=kpi_by_route]")
    routes.get_by_role("button", name="Items").click()
    items = [int(text) for text in routes.locator("tbody td:nth-child(9)").all_inner_texts()]
    assert items == sorted(items, reverse=True)
    routes.get_by_role("button", name="Items").click()
    expect(routes.locator("th[aria-sort]")).to_have_attribute("aria-sort", "ascending")
    routes.get_by_role("searchbox").fill("sao paulo")
    texts = routes.locator("tbody tr").all_inner_texts()
    assert texts
    assert all("São Paulo" in text for text in texts)


# ---------------------------------------------------------------- CSV
def _saved(page: Page, scope: str, folder: Path) -> tuple[str, bytes]:
    with page.expect_download() as download:
        page.locator(scope).get_by_role("button", name="Download CSV").click()
    path = folder / "saved.csv"
    download.value.save_as(path)
    return download.value.suggested_filename, path.read_bytes()


def _as_read(rows: list[dict[str, Any]], places: dict[str, int]) -> list[dict[str, str]]:
    return [
        {
            column: ""
            if value is None
            else f"{value:.{places.get(column, 0)}f}"
            if isinstance(value, int | float)
            else value
            for column, value in row.items()
        }
        for row in rows
    ]


def test_the_csv_file_holds_exactly_the_listed_rows(
    page: Page, address: str, dashboard_export: Export, tmp_path: Path
) -> None:
    page.goto(f"{address}#from=2017-03&to=2017-05&show=orders&is_late=1")
    name, content = _saved(page, "dialog", tmp_path)
    assert name == "synthetic-orders-2017-03-to-2017-05.csv"
    expect(page.locator("dialog .toast")).to_have_text(f"Saved as {name}")
    late = [
        row
        for row in _lines(dashboard_export, "orders", is_late=1)
        if "2017-03" <= row["calendar_month"] <= "2017-05"
    ]
    two = ("delivery_days", "item_value", "freight_value", "avg_review_score")
    saved = list(csv.DictReader(content.decode().splitlines()))
    assert content.count(b"\r\n") == len(late) + 1
    key = json.dumps
    assert sorted(saved, key=key) == sorted(_as_read(late, dict.fromkeys(two, 2)), key=key)


def test_a_kpi_table_is_saved_for_the_chosen_months(
    page: Page, address: str, dashboard_export: Export, tmp_path: Path
) -> None:
    page.goto(f"{address}#from=2018-01&to=2018-01")
    name, content = _saved(page, "#routes", tmp_path)
    assert name == "synthetic-kpi-by-route-2018-01-to-2018-01.csv"
    table = dashboard_export["ranges"]["kpi_by_route"]
    rows = [dict(zip(table["columns"], r, strict=True)) for r in table["rows"]["2018-01/2018-01"]]
    one = {"on_time_pct": 1, "freight_pct": 1}
    two = ("avg_delivery_days", "avg_transit_days", "item_value", "freight_value")
    saved = list(csv.DictReader(content.decode().splitlines()))
    key = json.dumps
    assert sorted(saved, key=key) == sorted(_as_read(rows, one | dict.fromkeys(two, 2)), key=key)


def test_text_in_a_csv_file_is_never_a_formula(page: Page, address: str) -> None:
    page.goto(address)
    rows = [{"category": '=1+1,"x"', "items": -5, "seller_state": None}]
    assert page.evaluate("(rows) => csv(rows)", rows) == (
        'category,items,seller_state\r\n"\'=1+1,""x""",-5,\r\n'
    )


# ---------------------------------------------------------------- loading and errors
def test_the_page_says_that_it_is_loading_until_the_script_has_run(
    chrome: Browser, address: str
) -> None:
    context = chrome.new_context(java_script_enabled=False)
    page = context.new_page()
    page.goto(address)
    expect(page.get_by_text("Loading the data")).to_be_visible()
    expect(page.locator("main")).to_be_hidden()
    context.close()


def test_damaged_data_shows_an_error_and_not_a_half_drawn_page(
    chrome: Browser, dashboard_export: Export, tmp_path: Path
) -> None:
    page = chrome.new_page()
    page.goto(_write(tmp_path, json.dumps(dashboard_export)[:-9]))
    expect(page.get_by_role("alert")).to_contain_text("The data inside this page is missing")
    expect(page.get_by_role("button", name="Load again")).to_be_visible()
    for hidden in ("main", ".filter", "#loading"):
        expect(page.locator(hidden)).to_be_hidden()
    page.close()


def test_a_part_without_its_data_says_so_and_the_others_work(
    chrome: Browser, dashboard_export: Export, tmp_path: Path
) -> None:
    copied = json.loads(json.dumps(dashboard_export))
    del copied["ranges"]["kpi_by_seller"]["rows"]["2017-01/2017-12"]
    page = chrome.new_page()
    page.goto(_write(tmp_path, json.dumps(copied)))
    failed = page.locator("#sellers .failed")
    expect(failed).to_be_hidden()
    page.get_by_role("button", name="2017", exact=True).click()
    expect(failed).to_contain_text("could not be drawn")
    expect(page.locator("#sellers [data-chart]")).to_be_hidden()
    expect(page.locator("[data-chart=states] li")).not_to_have_count(0)
    page.get_by_role("button", name="All", exact=True).click()
    expect(failed).to_be_hidden()
    page.close()


# ---------------------------------------------------------------- layouts
@pytest.mark.parametrize("size", SIZES)
def test_nothing_is_cut_off_on_any_screen(chrome: Browser, address: str, size: str) -> None:
    width, height = SIZES[size]
    context = chrome.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    page.goto(address)
    for summary in page.locator("summary").all():
        summary.click()
    overflow = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    assert page.evaluate(overflow) <= 0
    columns = page.evaluate(
        "() => getComputedStyle(document.querySelector('main')).gridTemplateColumns"
    )
    assert len(columns.split()) == (1 if size == "phone" else 2)

    # The label and the chosen months stay in view.
    page.mouse.wheel(0, 3000)
    page.wait_for_function("scrollY > 1000")
    for selector in (".notice", "#first"):
        box = page.locator(selector).bounding_box()
        assert box is not None
        assert 0 <= box["y"] < 150, selector

    page.evaluate("location.hash = 'show=items'")
    dialog = page.locator("dialog")
    expect(dialog).to_be_visible()
    box = dialog.bounding_box()
    assert box is not None
    assert box["x"] >= 0
    assert box["x"] + box["width"] <= width
    assert box["height"] <= height
    assert (box["width"] == width) == (size == "phone")
    assert dialog.evaluate("(node) => node.scrollWidth - node.clientWidth") <= 0
    context.close()


def test_the_page_contains_every_column_name(dashboard_export: Export) -> None:
    """A column without a heading would be missing from the tables."""
    text = (ROOT / "dashboard" / "format.js").read_text(encoding="utf-8")
    named = set(re.findall(r"^  (\w+): \[", text, re.MULTILINE))
    tables = [*dashboard_export["ranges"].values(), *dashboard_export["details"].values()]
    columns = {column for table in tables for column in table["columns"]}
    assert columns - named == {
        "sort_order",
        "order_item_id",
        "payment_sequential",
        "is_delivered",
        "is_late",
    }
