"""The exploratory analysis on SYNTHETIC data, without a database.

The sample is random: apart from arithmetic links, there is nothing to find in it. The
tests therefore check both directions. On the sample the analysis must not claim an
effect, and an effect that a test plants must be found.
"""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from eda_model import sample_dataset
from helpers import load_ci_script
from olist_analytics.eda import (
    customer_analysis,
    data_quality,
    delivery_analysis,
    order_analysis,
    product_analysis,
    reconciliation,
    seller_analysis,
)
from olist_analytics.eda import statistical_analysis as st
from olist_analytics.eda.data_loader import Dataset, distance_km, make_dataset, set_types
from olist_analytics.eda.insights_generator import (
    NO_EFFECT,
    OPEN,
    RULES,
    VERIFIED,
    gather,
    generate_hypotheses,
    generate_insights,
)
from olist_analytics.eda.report import render_insights
from olist_analytics.eda.run_eda import AnalysisError, main, write_analysis
from olist_analytics.eda.text import money, number, p_value
from olist_analytics.eda.visualizations import CHARTS

verify_eda = load_ci_script("verify_eda")


@pytest.fixture(scope="module")
def data(sample_dir: Path) -> Dataset:
    return sample_dataset(sample_dir)


@pytest.fixture(scope="module")
def output(data: Dataset, tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("eda")
    write_analysis(data, folder, 10)
    return folder


def _with_orders(data: Dataset, **columns: Any) -> Dataset:
    """The dataset with other order columns; views that rest on them are recalculated."""
    changed = replace(data, orders=data.orders.assign(**columns))
    kpis = dict(data.kpis)
    for view, frame in (
        ("kpi_overview", reconciliation._overview(changed)),
        ("kpi_by_customer_state", reconciliation._orders_by(changed, "customer_state")),
        ("kpi_by_seller", reconciliation._items_by(changed, ["seller_id"])),
        ("kpi_by_month", reconciliation._orders_by(changed, "calendar_month")),
    ):
        kpis[view] = (
            frame
            if view != "kpi_overview"
            else data.kpis[view].assign(
                **{name: frame[name].to_numpy() for name in frame if name in data.kpis[view]}
            )
        )
    return replace(changed, kpis=kpis)


def _titles(data: Dataset) -> dict[str, str]:
    topics = generate_insights(gather(data, 10))
    return {insight.title: insight.status for insights in topics.values() for insight in insights}


# ---------------------------------------------------------------- loading and types
def test_invalid_values_become_missing_and_never_zero() -> None:
    frame = pd.DataFrame(
        {
            "price": ["12.50", "abc", None, float("inf")],
            "purchase_date": ["2017-01-02", "not a date", None, "2017-02-30"],
            "category": ["toys", None, "toys", "auto"],
        }
    )
    typed = set_types(frame)
    assert typed["price"].isna().tolist() == [False, True, True, True]
    assert typed["purchase_date"].isna().tolist() == [False, True, True, True]
    assert typed["category"].isna().sum() == 1
    assert frame["price"].iloc[1] == "abc", "the input must not change"


def test_items_and_payments_keep_their_rows_and_know_their_order(data: Dataset) -> None:
    assert (len(data.orders), len(data.items), len(data.payments)) == (400, 467, 427)
    assert data.items["customer_state"].notna().all()
    late = data.items.merge(data.orders[["order_key", "is_late"]], on="order_key")
    pd.testing.assert_series_equal(late["is_late_x"], late["is_late_y"], check_names=False)


def test_an_order_that_is_there_twice_is_refused(data: Dataset) -> None:
    twice = pd.concat([data.orders, data.orders.iloc[:1]])
    items = data.items[["order_key", "seller_latitude", "seller_longitude"]]
    with pytest.raises(pd.errors.MergeError):
        make_dataset(twice, items, data.payments, {}, is_synthetic=True)


def test_distance_between_known_places() -> None:
    # São Paulo to Rio de Janeiro: about 360 km in a straight line.
    lat, lon = pd.Series([-23.55, -23.55, None]), pd.Series([-46.63, -46.63, -46.63])
    found = distance_km(lat, lon, pd.Series([-22.91, -23.55, 0]), pd.Series([-43.17, -46.63, 0]))
    assert found.iloc[0] == pytest.approx(361, abs=3)
    assert found.iloc[1] == 0
    assert np.isnan(found.iloc[2])


# ---------------------------------------------------------------- data quality
def test_missing_values_and_duplicates_are_counted() -> None:
    frame = pd.DataFrame(
        {
            "seller_key": [1, 2, 3, 4],
            "state": ["SP", "SP", None, None],
            "city": ["a", "a", "b", "c"],
        }
    )
    profile = data_quality.profile_table("dim_seller", frame)
    assert profile.rows == 4
    assert profile.duplicate_rows == 1, "the generated key must not hide the second row"
    missing = data_quality.missing_values((profile,))
    assert missing.to_dict("records") == [
        {"table": "dim_seller", "column": "state", "missing": 2, "share": 0.5}
    ]


def test_a_repeated_order_key_of_a_fact_table_is_no_generated_key() -> None:
    frame = pd.DataFrame({"order_key": [1, 1, 2], "value": [5, 6, 5]})
    assert data_quality.duplicate_rows(frame) == 0
    assert data_quality.duplicate_rows(pd.concat([frame, frame.iloc[:1]])) == 1
    assert data_quality.duplicate_rows(pd.DataFrame()) == 0


def test_date_coverage_counts_days_without_orders() -> None:
    orders = pd.DataFrame(
        {"purchase_date": pd.to_datetime(["2017-01-01", "2017-01-01", "2017-01-04", None])}
    )
    found = data_quality.date_coverage(orders)
    assert (found["days"], found["days_without_orders"]) == (4, 2)
    assert data_quality.date_coverage(orders.iloc[3:])["first"] is None


def test_unusual_values_of_the_sample(data: Dataset) -> None:
    table = data_quality.unusual_values(data.orders, data.items, data.payments)
    found = table.set_index("case")["rows"]
    assert found["Orders without items"] == (data.orders["items"] == 0).sum() == 15
    assert found["Orders without payment"] == 1
    assert found["Status delivered but no delivery date"] == 5
    assert (table["rows"] <= table["of"]).all()


# ---------------------------------------------------------------- KPIs
def test_the_loaded_rows_add_up_to_every_kpi_view(data: Dataset) -> None:
    found = reconciliation.reconcile(data)
    assert [r.view for r in found] == list(data.kpis)
    assert all(r.values > 0 for r in found)
    assert not [r for r in found if r.differences]


@pytest.mark.parametrize(
    ("table", "column", "views"),
    [
        ("orders", "item_value", {"kpi_overview", "kpi_by_month", "kpi_by_order_status"}),
        ("orders", "is_late", {"kpi_overview", "kpi_by_seller", "kpi_by_route"}),
        ("orders", "transit_seconds", {"kpi_delivery_stages_by_month"}),
        ("orders", "review_score_total", {"kpi_by_delivery_result"}),
        ("items", "price", {"kpi_by_category", "kpi_by_seller"}),
        ("payments", "payment_value", {"kpi_by_payment_type"}),
    ],
)
def test_one_wrong_value_stops_the_report(
    data: Dataset, tmp_path: Path, table: str, column: str, views: set[str]
) -> None:
    frame = getattr(data, table).copy()
    row = frame.index[frame[column].notna() & (frame[column] >= 0)][0]
    amount = {"is_late": 1 - 2 * frame.loc[row, "is_late"]} if column == "is_late" else {}
    step = amount.get(column, 0.01 if column in {"item_value", "price", "payment_value"} else 86400)
    frame[column] = frame[column].astype(float)
    frame.loc[row, column] += step
    broken = replace(data, **{table: frame})
    wrong = {r.view for r in reconciliation.reconcile(broken) if r.differences}
    assert views <= wrong
    with pytest.raises(AnalysisError, match="differ from the KPI views"):
        write_analysis(broken, tmp_path / "out", 10)
    assert not (tmp_path / "out").exists()


def test_a_lost_row_stops_the_report(data: Dataset) -> None:
    broken = replace(data, items=data.items.iloc[1:])
    assert any(r.differences for r in reconciliation.reconcile(broken))


# ---------------------------------------------------------------- analyses
def test_months_without_orders_are_shown_and_weak_edges_are_not_used_for_trends(
    data: Dataset,
) -> None:
    kpis = data.kpis["kpi_by_month"].astype({"calendar_month": str})
    months = kpis.sort_values("calendar_month", ignore_index=True)
    months = months.drop(index=4)
    months.loc[months["calendar_month"].isin(["2017-01", "2018-08", "2017-09"]), "orders"] = 1
    found = order_analysis.by_month(replace(data, kpis={**data.kpis, "kpi_by_month": months}))
    found = found.set_index("calendar_month")
    assert found.loc["2017-05", "orders"] == 0
    assert np.isnan(found.loc["2017-05", "on_time_pct"]), "unknown, not 0% on time"
    assert not found.loc["2017-01", "full"]
    assert not found.loc["2018-08", "full"]
    assert found.loc["2017-09", "full"], "a weak month in between belongs to the trend"


def test_order_tables_count_every_order_once(data: Dataset) -> None:
    assert order_analysis.by_year(data)["orders"].sum() == 400
    assert order_analysis.basket_sizes(data)["orders"].sum() == 385
    assert order_analysis.purchase_times(data).to_numpy().sum() == 400
    assert order_analysis.order_values(data).sum() == pytest.approx(354118.22)


def test_customers_are_people_not_orders(data: Dataset) -> None:
    repeat = customer_analysis.repeat_purchases(data)
    assert (repeat["customers"], repeat["repeat_customers"]) == (340, 58)
    segments = customer_analysis.segments(data)
    assert segments["customer_share"].sum() == pytest.approx(1)
    assert segments["item_value"].sum() == pytest.approx(354118.22)


def test_actual_days_agree_with_the_definition_of_late(data: Dataset) -> None:
    accuracy = delivery_analysis.promise_accuracy(data)
    late = accuracy["actual_days"] > accuracy["promised_days"]
    assert (late == (accuracy["is_late"] == 1)).all()


def test_freight_groups_hold_every_delivered_order_with_items(data: Dataset) -> None:
    groups = delivery_analysis.by_freight(data)
    delivered = delivery_analysis.delivered_orders(data)
    assert groups["orders"].sum() == (delivered["items"] > 0).sum()
    assert groups["median_freight"].is_monotonic_increasing
    same = replace(data, orders=data.orders.assign(freight_value=10.0))
    assert delivery_analysis.by_freight(same).empty


def test_category_and_payment_tables(data: Dataset) -> None:
    categories = product_analysis.by_category(data)
    assert categories["cumulated_share"].iloc[-1] == pytest.approx(1)
    assert (categories["avg_price"] * categories["items"]).sum() == pytest.approx(354118.22)
    assert product_analysis.by_installments(data)["share"].sum() == pytest.approx(1)
    assert product_analysis.value_by_payment_type(data)["orders"].sum() == 399


def test_sellers_are_rated_against_all_and_only_with_enough_deliveries() -> None:
    kpis = pd.DataFrame(
        {
            "seller_id": ["bad", "good", "small", *(f"s{i}" for i in range(20))],
            "orders": [100, 100, 3, *[100] * 20],
            "delivered_orders": [100, 100, 3, *[100] * 20],
            "late_orders": [60, 0, 3, *[20] * 20],
            "item_value": 1.0,
        }
    )
    source: Any = type("Kpis", (), {"kpis": {"kpi_by_seller": kpis}})
    rating = seller_analysis.by_seller(source, 10).set_index("seller_id")["rating"]
    assert rating["bad"] == seller_analysis.BELOW
    assert rating["good"] == seller_analysis.ABOVE
    assert rating["small"] == seller_analysis.NOT_RATED
    assert set(rating[[f"s{i}" for i in range(20)]]) == {seller_analysis.USUAL}


# ---------------------------------------------------------------- statistics
def test_describe_leaves_missing_values_out() -> None:
    row = st.describe({"x": pd.Series([1.0, 2.0, 3.0, 4.0, None])}).iloc[0]
    assert (row["n"], row["missing"], row["mean"], row["median"]) == (4, 1, 2.5, 2.5)
    assert row["std"] == pytest.approx(1.29099, abs=1e-5)
    assert np.isnan(st.describe({"x": pd.Series([], dtype=float)}).iloc[0]["mean"])


def test_outliers_of_symmetric_and_skewed_values() -> None:
    symmetric = pd.Series([*range(1, 21), 200, -200], dtype=float)
    found = st.find_outliers("x", symmetric)
    assert (found.scale, found.below, found.above) == ("linear", 1, 1)
    # A log-normal measure: the plain rule would call many ordinary values outliers.
    skewed = pd.Series(np.exp(np.random.default_rng(1).normal(4, 1, 2000)))
    found = st.find_outliers("x", skewed)
    q25, q75 = skewed.quantile(0.25), skewed.quantile(0.75)
    assert found.scale == "logarithmic"
    assert found.below + found.above < 40 < (skewed > q75 + 1.5 * (q75 - q25)).sum()
    assert st.find_outliers("x", pd.Series([None], dtype=float)).rows == 0


def test_wilson_interval_equals_published_values() -> None:
    # 8 of 10: 49.0 % to 94.3 % (Wilson score interval without continuity correction).
    found = st.wilson_interval(pd.Series([8, 0, 0]), pd.Series([10, 5, 0]))
    assert found.loc[0].tolist() == pytest.approx([0.490, 0.943], abs=1e-3)
    assert found.loc[1, "low"] == 0
    assert found.loc[2].isna().all()


def test_concentration() -> None:
    assert st.gini(pd.Series([5, 5, 5, 5])) == pytest.approx(0)
    assert st.gini(pd.Series([0, 0, 0, 1])) == pytest.approx(0.75)
    assert np.isnan(st.gini(pd.Series([0, 0])))
    assert st.top_share(pd.Series([70, 10, 10, 10]), 0.25) == pytest.approx(0.7)


def test_group_comparison_has_the_right_sign_and_size() -> None:
    low, high = pd.Series(range(20)), pd.Series(range(100, 120))
    test = st.compare_groups("n", "q", low, high)
    assert test.effect == -1
    assert test.verdict == st.SUPPORTED
    assert st.compare_groups("n", "q", low, low).effect == pytest.approx(0)
    assert st.compare_groups("n", "q", low.head(3), high).verdict == st.UNTESTED


def test_correlation_ignores_the_scale_and_missing_pairs() -> None:
    x = pd.Series([*range(1, 30), None], dtype=float)
    assert st.correlate("n", "q", x, np.exp(x / 5)).effect == pytest.approx(1)
    assert st.correlate("n", "q", x, -x).rows == 29
    assert st.correlate("n", "q", x, x * 0).verdict == st.UNTESTED


def test_shares_of_groups() -> None:
    n = pd.Series([200, 200])
    different = st.compare_shares("n", "q", pd.Series([20, 100]), n)
    assert different.effect == pytest.approx(0.436, abs=1e-3)  # phi of this 2x2 table
    assert different.verdict == st.SUPPORTED
    assert st.compare_shares("n", "q", pd.Series([20, 21]), n).verdict == st.NOT_FOUND
    assert st.compare_shares("n", "q", pd.Series([0, 0]), n).verdict == st.UNTESTED


def test_trend_is_robust_against_one_extreme_month() -> None:
    values = pd.Series([10 + 2 * i for i in range(12)], dtype=float)
    values[11] = 500
    trend = st.find_trend("n", "q", values)
    assert trend.slope == pytest.approx(2)
    assert trend.test.verdict == st.SUPPORTED
    assert st.find_trend("n", "q", values.head(4)).test.verdict == st.UNTESTED


def test_tiny_effects_in_many_rows_do_not_count() -> None:
    test = st.TestResult("n", "q", "Spearman's rho", 0.02, 1e-9, 1_000_000)
    assert test.verdict == st.NEGLIGIBLE


def test_holm_correction() -> None:
    def result(p: float) -> st.TestResult:
        return st.TestResult("n", "q", "Spearman's rho", 0.5, p, 10)

    adjusted = [t.adjusted_p for t in st.adjust([result(0.03), result(0.01), result(0.04)])]
    assert adjusted == pytest.approx([0.06, 0.03, 0.06])
    assert np.isnan(st.adjust([result(float("nan"))])[0].adjusted_p)


# ---------------------------------------------------------------- insights
def test_random_data_leads_to_no_claims(data: Dataset) -> None:
    evidence = gather(data, 10)
    supported = {name for name, t in evidence.tests.items() if t.verdict == st.SUPPORTED}
    # Transit time and the promise make an order late by arithmetic. All else is chance.
    assert supported == {"transit", "promise"}


def test_every_insight_answers_all_five_questions(data: Dataset) -> None:
    topics = generate_insights(gather(data, 10))
    insights = [insight for found in topics.values() for insight in found]
    assert len(insights) == sum(len(rules) for rules in RULES.values())
    for i in insights:
        for text in (i.title, i.basis, i.shows, i.matters, i.impact, i.action, i.limits):
            assert text.strip(), i.title
            assert not re.search(r"\bnan\b|None|NaT|inf\b", text), text


def test_a_planted_effect_is_found_with_its_direction(data: Dataset) -> None:
    late = data.orders["is_late"]
    worse = _with_orders(data, review_score=pd.Series(np.where(late == 1, 1.0, 5.0)))
    assert _titles(worse)["Late orders get worse reviews"] == VERIFIED
    claims = [h.claim for h in generate_hypotheses(gather(worse, 10))]
    assert "Being late lowers the review score." in claims
    better = _with_orders(data, review_score=pd.Series(np.where(late == 1, 5.0, 1.0)))
    assert _titles(better)["Late orders get better reviews"] == VERIFIED
    claims = [h.claim for h in generate_hypotheses(gather(better, 10))]
    assert "Being late lowers the review score." not in claims


def test_planted_differences_between_states_and_with_freight(data: Dataset) -> None:
    delivered = data.orders["is_delivered"] == 1
    south = data.orders["customer_state"].astype(str).isin(["SP", "PR", "RS", "SC"])
    changed = _with_orders(
        data,
        is_late=pd.Series(np.where(south, 0.0, 1.0)).where(delivered),
        freight_value=data.orders["delivery_days"].fillna(1) * 2,
    )
    titles = _titles(changed)
    assert titles["Punctuality depends on the customer's state"] == VERIFIED
    assert titles["Freight cost and delivery performance are linked"] == VERIFIED


def test_little_data_leaves_questions_open(data: Dataset) -> None:
    titles = _titles(_with_orders(data, is_late=data.orders["is_late"] * 0))
    assert titles["Too few reviews of late orders to compare"] == OPEN
    assert list(_titles(data).values()).count(NO_EFFECT) >= 5


def test_the_label_of_the_data_is_never_missing(data: Dataset) -> None:
    synthetic = render_insights(gather(data, 10), "r.md")
    original = render_insights(gather(replace(data, is_synthetic=False), 10), "r.md")
    assert "**Dataset:** SYNTHETIC" in synthetic
    assert "Do not act on it." in synthetic
    assert "**Dataset:** original Olist data" in original
    assert "SYNTHETIC" not in original.upper()


# ---------------------------------------------------------------- output
def test_the_output_has_every_file_and_every_chart(output: Path) -> None:
    assert verify_eda.chart_problems(output) == []
    assert len(list((output / "eda_charts_synthetic").glob("*.png"))) == len(CHARTS)
    report = (output / "eda_report_synthetic.md").read_text(encoding="utf-8")
    assert not re.search(r"\bnan\b|NaT|None\b", report)
    assert "<!--" not in report


def test_the_interactive_file_needs_no_internet(output: Path) -> None:
    page = (output / "eda_interactive_synthetic.html").read_text(encoding="utf-8")
    assert "SYNTHETIC sample data" in page
    assert not re.search(r"<(script|link|img)[^>]+(src|href)=", page)
    assert page.count('class="plotly-graph-div"') == 5


def test_charts_can_be_drawn_with_almost_no_data(data: Dataset, tmp_path: Path) -> None:
    """One order that was never delivered: empty charts say so, and nothing crashes."""
    orders = data.orders[data.orders["order_status"] == "shipped"].head(1)
    keys = orders["order_key"]
    small = replace(
        data,
        orders=orders,
        items=data.items[data.items["order_key"].isin(keys)],
        payments=data.payments[data.payments["order_key"].isin(keys)],
    )
    small = replace(small, kpis=_kpis_of(small, data))
    paths = write_analysis(small, tmp_path, 10)
    assert all(path.stat().st_size for path in paths)


def _kpis_of(small: Dataset, full: Dataset) -> dict[str, pd.DataFrame]:
    frames = {
        "kpi_overview": reconciliation._overview(small).assign(
            first_order_date=small.orders["purchase_date"].min(),
            last_order_date=small.orders["purchase_date"].max(),
        ),
        "kpi_by_month": reconciliation._orders_by(small, "calendar_month"),
        "kpi_by_customer_state": reconciliation._orders_by(small, "customer_state"),
        "kpi_delivery_stages_by_month": reconciliation._orders_by(small, "calendar_month"),
        "kpi_by_route": reconciliation._items_by(small, ["seller_state", "customer_state"]),
        "kpi_by_seller": reconciliation._items_by(small, ["seller_id"]).assign(seller_state="SP"),
        "kpi_by_category": reconciliation._categories(small),
        "kpi_by_delivery_result": reconciliation._orders_by(small, "delivery_result").assign(
            sort_order=5
        ),
        "kpi_by_payment_type": reconciliation._payments(small),
        "kpi_by_order_status": reconciliation._orders_by(small, "order_status"),
    }
    return {view: frames[view][list(full.kpis[view].columns)] for view in full.kpis}


def test_without_orders_there_is_no_report(data: Dataset, tmp_path: Path) -> None:
    with pytest.raises(AnalysisError, match="no orders"):
        write_analysis(replace(data, orders=data.orders.iloc[:0]), tmp_path / "out", 10)
    assert not (tmp_path / "out").exists()


def test_original_data_gets_other_file_names(data: Dataset, tmp_path: Path) -> None:
    write_analysis(replace(data, is_synthetic=False), tmp_path, 10)
    names = {path.name for path in tmp_path.iterdir()}
    assert names == {
        "eda_report_original.md",
        "eda_insights_original.md",
        "eda_interactive_original.html",
        "eda_charts_original",
    }
    assert verify_eda.main([str(tmp_path)]) == 1


def test_verification_notices_changes(output: Path, tmp_path: Path) -> None:
    for name in verify_eda.TEXTS:
        (tmp_path / name).write_bytes((output / name).read_bytes())
    assert verify_eda.text_problems(tmp_path, output) == []
    assert "is missing" in verify_eda.chart_problems(tmp_path)[0]
    path = tmp_path / verify_eda.TEXTS[1]
    path.write_text(path.read_text("utf-8").replace("Verified", "Certain", 1), encoding="utf-8")
    assert "differs from the committed file" in verify_eda.text_problems(tmp_path, output)[0]


def test_only_the_memory_of_the_tables_may_differ(tmp_path: Path) -> None:
    """It depends on the version of Python. The numbers beside it do not."""
    for name in verify_eda.TEXTS:
        (tmp_path / name).write_bytes((verify_eda.REPORTS / name).read_bytes())
    path = tmp_path / verify_eda.TEXTS[0]
    report = path.read_text("utf-8")
    row = next(line for line in report.splitlines() if line.startswith("| `fact_orders` |"))
    cells = row.split(" | ")
    for column, is_problem in ((1, True), (2, True), (3, False), (4, True)):
        changed = [*cells]
        changed[column] = "7 |" if column == 4 else "7.77" if column == 3 else "7"
        path.write_text(report.replace(row, " | ".join(changed)), encoding="utf-8", newline="\n")
        assert bool(verify_eda.text_problems(tmp_path)) == is_problem, column


def test_numbers_as_text() -> None:
    assert number(1234.5, 1) == "1,234.5"
    assert number(-0.001, 2) == "0.00"
    assert number(-3) == "-3"
    assert money(None) == number(float("nan")) == "-"
    assert p_value(0.0004) == "< 0.001"


def test_wrong_options_and_missing_password(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main(["--min-deliveries", "0"])
    monkeypatch.setenv("OLIST_DB_BI_PASSWORD", "")
    assert main(["--schema-prefix", "olist_test"]) == 2
    assert "OLIST_DB_BI_PASSWORD" in capsys.readouterr().err
