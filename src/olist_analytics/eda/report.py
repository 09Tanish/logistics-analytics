"""The two Markdown files: the EDA report and the insights."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pandas as pd

from olist_analytics.eda import (
    customer_analysis,
    data_quality,
    delivery_analysis,
    order_analysis,
    product_analysis,
    seller_analysis,
)
from olist_analytics.eda.insights_generator import (
    NO_EFFECT,
    OPEN,
    VERIFIED,
    Evidence,
    Insight,
    generate_hypotheses,
    generate_insights,
)
from olist_analytics.eda.reconciliation import Reconciled
from olist_analytics.eda.statistical_analysis import (
    ALPHA,
    MIN_EFFECT,
    describe,
    find_outliers,
    gini,
    shape,
    top_share,
)
from olist_analytics.eda.text import (
    cell,
    money,
    number,
    p_value,
    percent,
    plural,
    points,
    rows,
    table,
)
from olist_analytics.eda.visualizations import CHARTS
from olist_analytics.quality import dataset_label

TOP = 10  # rows of a ranking


def _head(title: str, is_synthetic: bool) -> list[str]:
    lines = [f"# {title}", "", f"**Dataset:** {dataset_label(is_synthetic)}", ""]
    if is_synthetic:
        lines += [
            "> ⚠️ This report was produced from the **synthetic** sample. Its numbers are random "
            "and say nothing about the real Olist business. It shows what the analysis does. "
            "Do not act on it.",
            "",
        ]
    return lines


def _integer(value: Any) -> str:
    return number(value)


def _one(value: Any) -> str:
    return number(value, 1)


def _two(value: Any) -> str:
    return number(value, 2)


class _Report:
    """Collects lines; charts are linked relative to the report."""

    def __init__(self, title: str, is_synthetic: bool, charts: str) -> None:
        self.lines = _head(title, is_synthetic)
        self._charts = charts
        self._titles = {chart.name: chart.title for chart in CHARTS}

    def add(self, *lines: str) -> None:
        self.lines += [*lines, ""]

    def chart(self, name: str) -> None:
        self.add(f"![{self._titles[name]}]({self._charts}/{name}.png)")

    def text(self) -> str:
        return "\n".join(self.lines).rstrip() + "\n"


def render_report(evidence: Evidence, reconciled: Sequence[Reconciled], charts: str) -> str:
    """The EDA report. ``charts`` is the folder of the pictures, relative to the report."""
    report = _Report("EDA report", evidence.data.is_synthetic, charts)
    report.add(
        "Method and definitions: `docs/EDA.md`. KPI definitions: `docs/KPIS.md`. Findings and "
        "actions are in the insights file next to this report."
    )
    _summary(report, evidence)
    _overview(report, evidence)
    _orders(report, evidence)
    _delivery(report, evidence)
    _customers_and_sellers(report, evidence)
    _products_and_payments(report, evidence)
    _statistics(report, evidence)
    _reconciliation(report, reconciled)
    return report.text()


def _summary(report: _Report, e: Evidence) -> None:
    row = e.data.kpis["kpi_overview"].iloc[0]
    values = order_analysis.order_values(e.data)
    repeat = customer_analysis.repeat_purchases(e.data)
    report.add("## 1. Key figures")
    report.add(
        *rows(
            ["Figure", "Value"],
            [
                ["Orders", number(row["orders"])],
                [
                    "Purchases",
                    f"{row['first_order_date']:%Y-%m-%d} to {row['last_order_date']:%Y-%m-%d}",
                ],
                ["Customers", number(repeat["customers"])],
                ["Sellers", number(len(e.sellers))],
                ["Item value", money(row["item_value"])],
                ["Freight", f"{money(row['freight_value'])} ({points(row['freight_pct'])})"],
                ["Average order value (items, without freight)", money(values.mean())],
                ["Median order value", money(values.median())],
                ["Delivered orders", number(row["delivered_orders"])],
                ["On time", points(row["on_time_pct"])],
                ["Average delivery time", f"{_two(row['avg_delivery_days'])} days"],
                ["Average delay of late orders", f"{_two(row['avg_days_late'])} days"],
                ["Average review score", _two(row["avg_review_score"])],
            ],
            right=[False, True],
        )
    )


def _overview(report: _Report, e: Evidence) -> None:
    report.add("## 2. Dataset overview")
    coverage = data_quality.date_coverage(e.data.orders)
    report.add(
        f"The warehouse holds purchases from {coverage['first']} to {coverage['last']}: "
        f"{number(coverage['days'])} days, of which {number(coverage['days_without_orders'])} "
        "have no order."
    )
    if e.data.tables:
        report.add("### Tables")
        report.add(
            *rows(
                ["Table", "Rows", "Columns", "Memory (MB)", "Repeated rows"],
                [
                    [
                        f"`{t.name}`",
                        number(t.rows),
                        number(len(t.columns)),
                        _two(t.memory_mb),
                        number(t.duplicate_rows),
                    ]
                    for t in e.data.tables
                ],
                right=[False, True, True, True, True],
            )
        )
        report.add(
            "A repeated row equals an earlier one in every column but the table's own generated "
            "key. Duplicates of the source files are removed before the warehouse is built; the "
            "data-quality report counts them."
        )
        report.add("### Columns")
        for t in e.data.tables:
            report.add(
                "<details>",
                f"<summary>{t.name}</summary>",
                "",
                *rows(
                    ["Column", "Type in pandas", "Missing", "Distinct values"],
                    [
                        [f"`{c.name}`", c.dtype, number(c.missing), number(c.distinct)]
                        for c in t.columns
                    ],
                    right=[False, False, True, True],
                ),
                "",
                "</details>",
            )
        report.add("### Missing values")
        missing = data_quality.missing_values(e.data.tables)
        if missing.empty:
            report.add("No column has missing values.")
        else:
            report.add(
                *table(
                    missing,
                    {
                        "table": ("Table", None),
                        "column": ("Column", None),
                        "missing": ("Missing", _integer),
                        "share": ("Share", percent),
                    },
                )
            )
        report.add(
            "Missing dates belong to orders that did not get that far, for example canceled "
            "ones. The analysis leaves missing values out of each calculation and never fills them."
        )
    if e.data.relations:
        report.add("### Relations")
        report.add(
            *rows(
                ["Table", "points to", "Orphans", "Never referred to", "Most rows per key"],
                [
                    [
                        f"`{r.child}`",
                        f"`{r.parent}`",
                        number(r.orphans),
                        number(r.parents_without_child),
                        number(r.max_children),
                    ]
                    for r in e.data.relations
                ],
                right=[False, False, True, True, True],
            )
        )
    report.add("### Values that need care")
    report.add(
        *table(
            data_quality.unusual_values(e.data.orders, e.data.items, e.data.payments),
            {
                "case": ("Case", None),
                "rows": ("Rows", _integer),
                "of": ("Of", _integer),
                "treatment": ("Treatment", None),
            },
        )
    )


def _orders(report: _Report, e: Evidence) -> None:
    report.add("## 3. Orders and sales")
    report.chart("orders_by_month")
    months = order_analysis.by_month(e.data)
    left_out = months.loc[~months["full"], "calendar_month"]
    report.add(
        "Item value is the revenue measure of this report: the prices of all items, without "
        "freight and including canceled orders, as in the KPI views."
        + (
            f" Trends leave out {plural(len(left_out), 'month')} at the edge of the data with few "
            f"orders: {', '.join(left_out)}."
            if len(left_out)
            else " All months have enough orders for the trends."
        )
    )
    report.add(
        *table(
            order_analysis.by_year(e.data),
            {
                "year": ("Year", None),
                "months": ("Months with orders", _integer),
                "orders": ("Orders", _integer),
                "item_value": ("Item value", money),
            },
        )
    )
    report.add(
        *table(
            months,
            {
                "calendar_month": ("Month", None),
                "orders": ("Orders", _integer),
                "item_value": ("Item value", money),
                "avg_order_value": ("Average order value", money),
                "on_time_pct": ("On time", points),
                "avg_delivery_days": ("Delivery days", _two),
            },
        )
    )
    report.add("### Order status")
    report.chart("order_status")
    report.add("### Order value and size")
    report.chart("order_values")
    report.add(
        *table(
            order_analysis.basket_sizes(e.data),
            {
                "items": ("Items in the order", None),
                "orders": ("Orders", _integer),
                "share": ("Share", percent),
            },
        )
    )
    several = (e.data.orders["sellers"] > 1).sum()
    report.add(f"{plural(int(several), 'order')} came from more than one seller.")
    report.add("### Time of purchase")
    report.chart("purchase_times")
    report.add("Times are those of the source, which does not name a time zone.")


def _delivery(report: _Report, e: Evidence) -> None:
    report.add("## 4. Delivery and logistics")
    report.chart("delivery_by_month")
    report.add(
        *table(
            delivery_analysis.by_result(e.data),
            {
                "delivery_result": ("Delivery result", None),
                "orders": ("Orders", _integer),
                "reviews": ("Reviews", _integer),
                "avg_review_score": ("Average review score", _two),
            },
        )
    )
    report.chart("reviews")
    report.add("### Delivery time")
    report.chart("delivery_days")
    report.chart("stages")
    report.add("### Promised and actual delivery")
    report.chart("delay")
    report.chart("promise")
    report.add(
        *table(
            delivery_analysis.by_punctuality(e.data),
            {
                "group": ("Delivered orders", None),
                "orders": ("Orders", _integer),
                "median_promised_days": ("Promised days (median)", _one),
                "median_delivery_days": ("Delivery days (median)", _one),
                "median_handling_days": ("Handling days (median)", _one),
                "median_transit_days": ("Transit days (median)", _one),
                "median_freight": ("Freight (median)", money),
                "mean_review_score": ("Review score (mean)", _two),
            },
        )
    )
    report.add("### By customer state")
    report.chart("on_time_by_state")
    report.add(
        *table(
            delivery_analysis.by_state(e.data),
            {
                "customer_state": ("State", None),
                "orders": ("Orders", _integer),
                "delivered_orders": ("Delivered", _integer),
                "late_orders": ("Late", _integer),
                "on_time_pct": ("On time", points),
                "avg_delivery_days": ("Delivery days", _two),
                "freight_pct": ("Freight", points),
                "avg_review_score": ("Review score", _two),
            },
        )
    )
    report.add("### Freight")
    report.chart("freight")
    bands = delivery_analysis.by_freight(e.data)
    if not bands.empty:
        report.add(
            *table(
                bands,
                {
                    "freight": ("Freight per order in R$", None),
                    "orders": ("Delivered orders", _integer),
                    "median_delivery_days": ("Delivery days (median)", _one),
                    "late_pct": ("Late", points),
                },
            )
        )


def _customers_and_sellers(report: _Report, e: Evidence) -> None:
    report.add("## 5. Customers and sellers")
    report.add("### Demand by region")
    report.chart("map")
    report.chart("orders_by_state")
    report.add("### Repeat purchases")
    repeat = customer_analysis.repeat_purchases(e.data)
    report.add(
        f"{number(repeat['repeat_customers'])} of {number(repeat['customers'])} customers "
        f"({percent(repeat['repeat_share'])}) ordered more than once. The median time between two "
        f"orders of a customer is {number(repeat['median_days_between'])} days."
    )
    report.add(
        *table(
            customer_analysis.segments(e.data),
            {
                "segment": ("Customer segment", None),
                "customers": ("Customers", _integer),
                "customer_share": ("Share of customers", percent),
                "item_value": ("Item value", money),
                "value_share": ("Share of value", percent),
            },
        )
    )
    report.add(
        "High spending means the top quarter of the customers by item value. Customers whose "
        "orders have no items are left out."
    )
    report.add("### Concentration")
    report.chart("concentration")
    people = customer_analysis.customers(e.data)["item_value"]
    report.add(
        *rows(
            ["", "Largest 1%", "Largest 10%", "Gini coefficient"],
            [
                [
                    name,
                    percent(top_share(values, 0.01)),
                    percent(top_share(values, 0.1)),
                    _two(gini(values)),
                ]
                for name, values in (
                    ("Sellers", e.sellers["item_value"]),
                    ("Customers", people[people > 0]),
                )
            ],
            right=[False, True, True, True],
        )
    )
    report.add("Share of the item value. A Gini coefficient of 0 means that all are equal.")
    report.add("### Seller performance")
    report.chart("sellers")
    report.add(
        *table(
            seller_analysis.segments(e.sellers),
            {
                "rating": ("Punctuality", None),
                "sellers": ("Sellers", _integer),
                "delivered_orders": ("Delivered", _integer),
                "late_orders": ("Late", _integer),
                "item_value": ("Item value", money),
            },
        )
    )
    report.add(f"The {TOP} sellers with the most orders:")
    report.add(
        *table(
            e.sellers.head(TOP),
            {
                "seller_id": ("Seller", None),
                "seller_state": ("State", None),
                "orders": ("Orders", _integer),
                "on_time_pct": ("On time", points),
                "avg_handling_days": ("Handling days", _two),
                "item_value": ("Item value", money),
                "rating": ("Punctuality", None),
            },
        )
    )


def _products_and_payments(report: _Report, e: Evidence) -> None:
    report.add("## 6. Products and payments")
    report.chart("categories")
    report.add(
        *table(
            product_analysis.by_category(e.data).head(TOP),
            {
                "category": ("Category", None),
                "items": ("Items", _integer),
                "item_value": ("Item value", money),
                "value_share": ("Share", percent),
                "cumulated_share": ("Cumulated", percent),
                "avg_price": ("Average price", money),
                "median_price": ("Median price", money),
                "freight_pct": ("Freight", points),
            },
        )
    )
    report.chart("prices")
    report.add("### Payment types")
    report.chart("payment_types")
    report.add(
        *table(
            product_analysis.by_payment_type(e.data),
            {
                "payment_type": ("Type", None),
                "orders": ("Orders", _integer),
                "payments": ("Payments", _integer),
                "payment_value": ("Value", money),
                "payment_value_pct": ("Share", points),
                "avg_installments": ("Installments", _two),
            },
        )
    )
    report.add("### Installments and order value")
    report.chart("installments")
    report.add(
        *table(
            product_analysis.value_by_payment_type(e.data).head(TOP),
            {
                "paid_with": ("Order paid with", None),
                "orders": ("Orders", _integer),
                "median_value": ("Median value", money),
                "mean_value": ("Average value", money),
            },
        )
    )


def _measures(e: Evidence) -> dict[str, pd.Series]:
    orders = e.data.orders
    delivered = delivery_analysis.delivered_orders(e.data)
    return {
        "Item value per order (R$)": order_analysis.order_values(e.data),
        "Freight per order (R$)": orders.loc[orders["items"] > 0, "freight_value"],
        "Item price (R$)": e.data.items["price"],
        "Payment value (R$)": e.data.payments["payment_value"],
        "Delivery days": delivered["delivery_days"],
        "Promised days": delivered["promised_days"],
        "Days after the promise": delivered["delivery_vs_estimate_days"],
        "Review score": orders["review_score"],
    }


def _statistics(report: _Report, e: Evidence) -> None:
    report.add("## 7. Statistics")
    report.add("### Distributions")
    measures = _measures(e)
    described = describe(measures)
    described["shape"] = described["skew"].map(shape)
    numbers = ("mean", "std", "min", "q25", "median", "q75", "p95", "max")
    headings = ("Mean", "Std. dev.", "Min", "25%", "Median", "75%", "95%", "Max")
    report.add(
        *table(
            described,
            {
                "measure": ("Measure", None),
                "n": ("Values", _integer),
                **{name: (head, _two) for name, head in zip(numbers, headings, strict=True)},
                "shape": ("Shape", None),
            },
        )
    )
    report.add("### Outliers")
    report.chart("outliers")
    report.add(
        *rows(
            ["Measure", "Scale", "Usual range", "Below", "Above", "Share"],
            [
                [
                    name,
                    found.scale,
                    f"{_two(found.low)} to {_two(found.high)}",
                    number(found.below),
                    number(found.above),
                    percent((found.below + found.above) / found.rows if found.rows else None, 2),
                ]
                for name, series in measures.items()
                if name != "Review score"  # five possible values have no outliers
                for found in [find_outliers(name, series)]
            ],
            right=[False, False, True, True, True, True],
        )
    )
    report.add(
        "Tukey's rule: more than 1.5 interquartile ranges outside the middle half. Outliers are "
        "counted and kept, because an expensive or slow order is still an order."
    )
    report.add("### Correlations")
    report.chart("correlations")
    report.add(
        "Two measures that move together do not have to cause each other. Some pairs are linked "
        "by definition: delivery time contains handling and transit time."
    )
    report.add("### Trends")
    report.add(
        *rows(
            ["Per month", "Change", "95% interval", "Months"],
            [
                [
                    trend.test.name,
                    _two(trend.slope),
                    f"{_two(trend.low)} to {_two(trend.high)}",
                    number(trend.test.rows),
                ]
                for trend in e.trends.values()
            ],
            right=[False, True, True, True],
        )
    )
    report.add("### Tests")
    limits = ", ".join(f"{name} {limit}" for name, limit in MIN_EFFECT.items() if limit)
    report.add(
        *rows(
            ["Question", "Values", "Effect", "p", "p corrected", "Result"],
            [
                [
                    test.question,
                    number(test.rows),
                    f"{test.measure} {_two(test.effect)}",
                    p_value(test.p_value),
                    p_value(test.adjusted_p),
                    test.verdict,
                ]
                for test in e.tests.values()
            ],
            right=[False, True, True, True, True, False],
        )
    )
    report.add(
        f"An effect is supported if its p-value, corrected for all tests of this table (Holm), is "
        f"below {ALPHA} and it is not too small to matter (at least {limits})."
    )


def _reconciliation(report: _Report, reconciled: Sequence[Reconciled]) -> None:
    report.add("## 8. Agreement with the KPI views")
    report.add(
        "The KPIs in this report come from the SQL views. Python added up the loaded rows once "
        "more, and every value agrees. Otherwise there would be no report."
    )
    report.add(
        *rows(
            ["View", "Rows", "Compared values", "Differences"],
            [
                [f"`{r.view}`", number(r.rows), number(r.values), number(len(r.differences))]
                for r in reconciled
            ],
            right=[False, True, True, True],
        )
    )


# ---------------------------------------------------------------- insights
def render_insights(evidence: Evidence, report_name: str) -> str:
    """Insights by status: verified ones, questions without an effect, hypotheses."""
    lines = _head("EDA insights", evidence.data.is_synthetic)
    topics = generate_insights(evidence)
    every = [insight for insights in topics.values() for insight in insights]
    hypotheses = generate_hypotheses(evidence)
    lines += [
        f"Numbers and charts: [{report_name}]({report_name}).",
        "",
        f"- **Verified ({_count(every, VERIFIED)})**: counted in the complete data, or a "
        "difference that a test supports.",
        f"- **No effect found ({_count(every, NO_EFFECT)})**: the data gives no reason to act.",
        f"- **Too little data ({_count(every, OPEN)})**: the question stays open.",
        f"- **Hypotheses ({len(hypotheses)})**: possible reasons that this data cannot prove.",
        "",
    ]
    for status, heading in (
        (VERIFIED, "Verified findings"),
        (NO_EFFECT, "No effect found"),
        (OPEN, "Too little data"),
    ):
        chosen = [
            (topic, insight)
            for topic, insights in topics.items()
            for insight in insights
            if insight.status == status
        ]
        if not chosen:
            continue
        lines += [f"## {heading}", ""]
        for topic, insight in chosen:
            lines += _insight(topic, insight)
    lines += ["## Hypotheses", ""]
    if not hypotheses:
        lines += ["None: no supported effect needs an explanation.", ""]
    for hypothesis in hypotheses:
        lines += [
            f"- **{hypothesis.claim}** {hypothesis.because} *How to check:* {hypothesis.check}"
        ]
    lines += [
        "",
        "## Limits of all findings",
        "",
        "- The data describes what happened, not why. No finding proves a cause.",
        "- No effect found does not prove that there is none. Few rows can hide a small effect.",
        "- It covers one marketplace and the months named in the report.",
        "- Customers can appear with several orders, which the tests treat as independent.",
        "- Costs, margins, carriers and marketing are not in the data.",
    ]
    return "\n".join(lines).rstrip() + "\n"


def _count(insights: Sequence[Insight], status: str) -> int:
    return sum(insight.status == status for insight in insights)


def _insight(topic: str, insight: Insight) -> list[str]:
    return [
        f"### {cell(insight.title)}",
        "",
        f"*{topic}. Basis: {insight.basis}.*",
        "",
        f"- **What the data shows:** {insight.shows}",
        f"- **Why it matters:** {insight.matters}",
        f"- **Possible impact:** {insight.impact}",
        f"- **Action to consider:** {insight.action}",
        f"- **Limits:** {insight.limits}",
        "",
    ]
