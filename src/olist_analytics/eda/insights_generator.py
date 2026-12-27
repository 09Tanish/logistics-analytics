"""Turn results into insights: what, why it matters, impact, action and limits.

A rule per topic writes the text from the numbers of this run. What a rule may claim
depends on its evidence:

* **Verified**: a complete count of the data, or a difference that a test supports
  after correcting for the number of tests and that is large enough to matter.
* **No effect found**: the test found nothing, or something too small to matter. That is
  no proof that there is no effect, but no reason to act either.
* **Hypothesis**: a possible reason. The data cannot prove it, so the report names a
  way to find out.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from olist_analytics.eda import (
    customer_analysis,
    delivery_analysis,
    order_analysis,
    product_analysis,
    seller_analysis,
)
from olist_analytics.eda.data_loader import Dataset
from olist_analytics.eda.statistical_analysis import (
    SUPPORTED,
    UNTESTED,
    TestResult,
    Trend,
    adjust,
    compare_groups,
    compare_shares,
    correlate,
    find_trend,
    top_share,
)
from olist_analytics.eda.text import (
    big_money,
    days,
    join,
    money,
    number,
    p_value,
    percent,
    plural,
    points,
)

VERIFIED, NO_EFFECT, OPEN = "Verified", "No effect found", "Too little data"
LOST = ("canceled", "unavailable")


@dataclass(frozen=True, slots=True)
class Insight:
    title: str
    status: str
    basis: str
    shows: str
    matters: str
    impact: str
    action: str
    limits: str


@dataclass(frozen=True, slots=True)
class Hypothesis:
    claim: str
    because: str
    check: str


@dataclass(frozen=True, slots=True)
class Evidence:
    """Results that several rules use, calculated once."""

    data: Dataset
    min_deliveries: int
    tests: dict[str, TestResult]
    trends: dict[str, Trend]
    sellers: pd.DataFrame
    states: pd.DataFrame  # with at least min_deliveries deliveries


def order_distances(data: Dataset) -> pd.Series:
    """Mean distance from the sellers to the customer, by ``order_key``."""
    return data.items.groupby("order_key")["distance_km"].mean()


def gather(data: Dataset, min_deliveries: int) -> Evidence:
    """Run every test of the report and correct them together."""
    orders = delivery_analysis.delivered_orders(data)
    late, on_time = orders[orders["is_late"] == 1], orders[orders["is_late"] == 0]
    states = delivery_analysis.by_state(data)
    states = states[states["delivered_orders"] >= min_deliveries]
    sellers = seller_analysis.by_seller(data, min_deliveries)
    rated = sellers[sellers["rating"] != seller_analysis.NOT_RATED]
    months = order_analysis.by_month(data)
    months = months[months["full"]]
    cards = product_analysis.card_payments(data)
    distance = orders["order_key"].map(order_distances(data))

    trends = {
        "orders": find_trend("Orders per month", "Does demand rise or fall?", months["orders"]),
        "on_time": find_trend(
            "On-time share per month",
            "Does punctuality change over time?",
            months["on_time_pct"],
        ),
        "delivery_days": find_trend(
            "Delivery time per month",
            "Does delivery get faster or slower?",
            months["avg_delivery_days"],
        ),
    }
    tests = {
        "review": compare_groups(
            "Review score, late against on time",
            "Do late orders get different reviews?",
            late["review_score"],
            on_time["review_score"],
        ),
        "handling": compare_groups(
            "Handling time, late against on time",
            "Do sellers take longer to hand over late orders?",
            late["handling_seconds"],
            on_time["handling_seconds"],
        ),
        "transit": compare_groups(
            "Transit time, late against on time",
            "Are late orders longer with the carrier?",
            late["transit_seconds"],
            on_time["transit_seconds"],
        ),
        "promise": compare_groups(
            "Promised days, late against on time",
            "Was less time promised for late orders?",
            late["promised_days"],
            on_time["promised_days"],
        ),
        "freight": compare_groups(
            "Freight, late against on time",
            "Do late orders cost a different freight?",
            late["freight_value"],
            on_time["freight_value"],
        ),
        "freight_days": correlate(
            "Freight and delivery time",
            "Does expensive freight mean faster or slower delivery?",
            orders["freight_value"].where(orders["items"] > 0),
            orders["delivery_days"],
        ),
        "distance": correlate(
            "Distance and delivery time",
            "Do longer distances take longer?",
            distance,
            orders["delivery_days"],
        ),
        "states": compare_shares(
            "Late share by customer state",
            "Does punctuality differ between states?",
            states["late_orders"],
            states["delivered_orders"],
        ),
        "sellers": compare_shares(
            "Late share by seller",
            "Does punctuality differ between sellers?",
            rated["late_orders"],
            rated["delivered_orders"],
        ),
        "installments": correlate(
            "Installments and payment value",
            "Are larger card payments split into more installments?",
            cards["payment_installments"],
            cards["payment_value"],
        ),
        **{f"trend_{name}": trend.test for name, trend in trends.items()},
    }
    adjusted = dict(zip(tests, adjust(list(tests.values())), strict=True))
    return Evidence(data, min_deliveries, adjusted, trends, sellers, states)


def _status(*tests: TestResult) -> str:
    """The status of a statement that rests on tests: one supported test is enough."""
    verdicts = [test.verdict for test in tests]
    if SUPPORTED in verdicts:
        return VERIFIED
    return OPEN if all(verdict == UNTESTED for verdict in verdicts) else NO_EFFECT


def _basis(*tests: TestResult) -> str:
    parts = [
        f"{test.measure} {number(test.effect, 2)}, p {_equals(p_value(test.adjusted_p))}"
        f" ({test.name}, {number(test.rows)} values): {test.verdict}"
        for test in tests
        if test.verdict != UNTESTED
    ]
    return "; ".join(parts) or "not tested: too few values"


def _equals(shown: str) -> str:
    return shown if shown.startswith("<") else f"= {shown}"


COUNT = "complete count of the data"


# ---------------------------------------------------------------- rules: delivery
def _punctuality(e: Evidence) -> Insight:
    row = e.data.kpis["kpi_overview"].iloc[0]
    return Insight(
        f"{points(row['on_time_pct'])} of the delivered orders arrived on time",
        VERIFIED,
        COUNT,
        f"{number(row['late_orders'])} of {number(row['delivered_orders'])} delivered orders "
        f"came after the promised date, on average {days(row['avg_days_late'])} late. "
        f"Delivery took {days(row['avg_delivery_days'])} on average.",
        "The promised date is what the customer planned with.",
        "Late orders cause questions, refunds and lost trust.",
        "Set a target for the on-time share and follow it every month.",
        "Orders still under way are missing. The last months therefore look better than they are.",
    )


def _promise(e: Evidence) -> Insight:
    accuracy = delivery_analysis.promise_accuracy(e.data)
    margin = accuracy["days_vs_promise"].median()
    test = e.tests["promise"]
    groups = delivery_analysis.by_punctuality(e.data).set_index("group")["median_promised_days"]
    early = f"{days(abs(margin))} {'before' if margin <= 0 else 'after'} the promised date"
    shorter = test.verdict == SUPPORTED and test.effect < 0
    return Insight(
        f"The typical order arrives {early}",
        VERIFIED,
        f"{COUNT}; {_basis(test)}",
        f"Half of the delivered orders arrive {early} or earlier. The median promise was "
        f"{days(groups['Late'])} for late orders and {days(groups['On time'])} for the others.",
        "The promise decides whether an order counts as late, as much as the transport does.",
        "A promise that is too long may cost sales, one that is too short makes orders late.",
        "Compare promised and actual days per route and adjust the promises that are often broken."
        if shorter
        else "Check per route whether a shorter promise could still be kept.",
        "The data does not say how the promised date was calculated.",
    )


def _stages(e: Evidence) -> Insight:
    handling, transit = e.tests["handling"], e.tests["transit"]
    groups = delivery_analysis.by_punctuality(e.data).set_index("group")
    status = _status(handling, transit)
    larger = "transit" if abs(transit.effect) >= abs(handling.effect) else "handling"
    title = {
        VERIFIED: f"Late orders differ from the others mostly in {larger} time",
        NO_EFFECT: "No clear difference between late and other orders in handling or transit time",
        OPEN: "Too few late orders to compare the delivery stages",
    }[status]
    action = {
        "transit": "Look at the carriers and routes with the longest transit first.",
        "handling": "Look at the sellers with the longest handling time first.",
    }[larger]
    return Insight(
        title,
        status,
        _basis(transit, handling),
        f"Median transit: {days(groups.loc['Late', 'median_transit_days'])} for late orders, "
        f"{days(groups.loc['On time', 'median_transit_days'])} for the others. Median handling: "
        f"{days(groups.loc['Late', 'median_handling_days'])} against "
        f"{days(groups.loc['On time', 'median_handling_days'])}.",
        "It shows which partner can shorten the delivery: the seller or the carrier.",
        "Work on the wrong stage costs money and changes little.",
        action if status == VERIFIED else "No action follows from this comparison.",
        "A longer stage makes an order late by arithmetic. This finds the place, not the reason. "
        "Only orders with all four timestamps are included.",
    )


def _reviews(e: Evidence) -> Insight:
    test = e.tests["review"]
    status = _status(test)
    groups = delivery_analysis.by_punctuality(e.data).set_index("group")["mean_review_score"]
    worse = test.effect < 0
    title = {
        VERIFIED: f"Late orders get {'worse' if worse else 'better'} reviews",
        NO_EFFECT: "No clear difference between the reviews of late and other orders",
        OPEN: "Too few reviews of late orders to compare",
    }[status]
    return Insight(
        title,
        status,
        _basis(test),
        f"The mean score is {number(groups['Late'], 2)} for late orders and "
        f"{number(groups['On time'], 2)} for orders on time (1 is worst, 5 is best).",
        "Reviews influence other customers and show how the service is felt.",
        "Fewer late orders could mean better reviews."
        if status == VERIFIED and worse
        else "This data gives no reason to expect better reviews from fewer late orders.",
        "Tell customers about a delay before they notice it, and ask for the review afterwards."
        if status == VERIFIED and worse
        else "Look for other reasons behind low scores, such as the product or the seller.",
        "Not every order has a review, and unhappy customers may write more often. Late orders "
        "can also differ in other ways, so this does not prove a cause.",
    )


def _states(e: Evidence) -> Insight:
    test, status = e.tests["states"], _status(e.tests["states"])
    states = e.states.sort_values(["on_time_pct", "customer_state"])
    title = {
        VERIFIED: "Punctuality depends on the customer's state",
        NO_EFFECT: "No clear difference in punctuality between states",
        OPEN: "Too few states with enough deliveries to compare",
    }[status]
    shows = f"No two states have {number(e.min_deliveries)} deliveries or more."
    if len(states) > 1:
        shows = _extremes(states)
    return Insight(
        title,
        status,
        _basis(test),
        shows,
        "A national average hides regions where the service is worse.",
        "Customers in weak regions may stop ordering."
        if status == VERIFIED
        else "Differences of this size also appear by chance.",
        "Set promised dates per state and review the carriers of the weakest states."
        if status == VERIFIED
        else "Do not rank states by these numbers.",
        f"Only states with at least {number(e.min_deliveries)} deliveries are compared. Distance, "
        "products and sellers also differ between states.",
    )


def _extremes(states: pd.DataFrame) -> str:
    def about(row: pd.Series) -> str:
        return (
            f"{row['customer_state']} with {points(row['on_time_pct'])} on time (95% interval "
            f"{number(row['on_time_low'])} to {number(row['on_time_high'])}%, "
            f"{number(row['delivered_orders'])} deliveries)"
        )

    return f"Lowest: {about(states.iloc[0])}. Highest: {about(states.iloc[-1])}."


def _freight(e: Evidence) -> Insight:
    late, time = e.tests["freight"], e.tests["freight_days"]
    status = _status(late, time)
    groups = delivery_analysis.by_punctuality(e.data).set_index("group")["median_freight"]
    slower = time.effect > 0
    title = {
        VERIFIED: "Freight cost and delivery performance are linked",
        NO_EFFECT: "No clear link between freight cost and delivery performance",
        OPEN: "Too few orders to compare freight and delivery",
    }[status]
    detail = ""
    if time.verdict == SUPPORTED:
        detail = f" Orders with higher freight took {'longer' if slower else 'less time'}."
    return Insight(
        title,
        status,
        _basis(late, time),
        f"The median freight is {money(groups['Late'])} for late orders and "
        f"{money(groups['On time'])} for orders on time.{detail}",
        "Customers expect a better service for a higher price.",
        "High freight together with slow delivery is the weakest offer in the shop."
        if status == VERIFIED and slower
        else "This data does not show that a higher price buys a faster delivery.",
        "Check the routes with both high freight and long delivery times."
        if status == VERIFIED and slower
        else "Compare carriers by price without expecting slower delivery from cheaper ones.",
        "Freight also depends on weight, size and distance. This is a link, not a cause.",
    )


def _distance(e: Evidence) -> Insight:
    test, status = e.tests["distance"], _status(e.tests["distance"])
    title = {
        VERIFIED: f"Longer distances go with {'longer' if test.effect > 0 else 'shorter'} delivery",
        NO_EFFECT: "No clear link between distance and delivery time",
        OPEN: "Too few known distances to compare",
    }[status]
    middle = order_distances(e.data).median()
    return Insight(
        title,
        status,
        _basis(test),
        f"Half of the orders travel {number(middle)} km or more from seller to customer.",
        "Distance is known when the order is placed, so a promise can take it into account.",
        "Sellers or stock closer to the customers would shorten the delivery."
        if status == VERIFIED and test.effect > 0
        else "This data does not show that shorter distances make delivery faster.",
        "Use the distance when calculating the promised date."
        if status == VERIFIED and test.effect > 0
        else "Look at handling and carriers before moving stock.",
        "Straight line between the middle points of two postcode areas, not the real route.",
    )


# ---------------------------------------------------------------- rules: demand
def _demand(e: Evidence) -> Insight:
    trend = e.trends["orders"]
    test, status = e.tests["trend_orders"], _status(e.tests["trend_orders"])
    direction = "rises" if trend.slope > 0 else "falls"
    title = {
        VERIFIED: f"Demand {direction}",
        NO_EFFECT: "Demand shows no clear trend",
        OPEN: "Too few months for a trend in demand",
    }[status]
    return Insight(
        title,
        status,
        _basis(test),
        f"The typical change is {number(trend.slope, 1)} orders per month (95% interval "
        f"{number(trend.low, 1)} to {number(trend.high, 1)}) over {number(test.rows)} full months.",
        "Staff, stock and carrier contracts are planned from the expected demand.",
        "Capacity that follows demand too late makes orders late."
        if status == VERIFIED and trend.slope > 0
        else "Planning with the current level is reasonable.",
        "Agree carrier capacity ahead of the growth."
        if status == VERIFIED and trend.slope > 0
        else "Review the plan every quarter.",
        (
            "With less than two years of data, a season can look like a trend. "
            if test.rows < 24
            else ""
        )
        + "Months at the edge with few orders are left out.",
    )


def _service_trend(e: Evidence) -> Insight:
    share, time = e.tests["trend_on_time"], e.tests["trend_delivery_days"]
    status = _status(share, time)
    slope, slope_days = e.trends["on_time"].slope, e.trends["delivery_days"].slope
    changes = []
    if share.verdict == SUPPORTED:
        changes.append(f"punctuality {'improves' if slope > 0 else 'gets worse'}")
    if time.verdict == SUPPORTED:
        changes.append(f"delivery gets {'slower' if slope_days > 0 else 'faster'}")
    title = {
        VERIFIED: join(changes)[:1].upper() + join(changes)[1:],
        NO_EFFECT: "Delivery performance shows no clear trend",
        OPEN: "Too few months for a trend in delivery performance",
    }[status]
    return Insight(
        title,
        status,
        _basis(share, time),
        f"The typical change per month is {number(slope, 1)} percentage points in the on-time "
        f"share and {number(slope_days, 2)} days in the delivery time.",
        "A slow change is easy to miss in monthly numbers.",
        "The change continues unless its reason is found."
        if status == VERIFIED
        else "Ups and downs between months are within the usual range.",
        "Compare the first and the last months by route and seller to find what changed."
        if status == VERIFIED
        else "Do not react to a single weak month.",
        "Recent months miss their slowest orders, because these are still under way.",
    )


def _regions(e: Evidence) -> Insight:
    states = delivery_analysis.by_state(e.data)
    top = states.head(3)
    share = top["orders"].sum() / states["orders"].sum()
    return Insight(
        f"The top {plural(len(top), 'state')} place {percent(share)} of the orders",
        VERIFIED,
        COUNT,
        f"{join(top['customer_state'])} lead with {number(top['orders'].sum())} of "
        f"{number(states['orders'].sum())} orders from {plural(len(states), 'state')}.",
        "It shows where delivery performance reaches the most customers.",
        "An improvement in these states has the largest effect on the average."
        if share >= 0.5
        else "Demand is spread out, so no single region decides the result.",
        "Start changes to delivery in these states."
        if share >= 0.5
        else "Plan delivery for the whole country.",
        "The state of the delivery address. The number of inhabitants is not considered.",
    )


def _lost_orders(e: Evidence) -> Insight:
    statuses = order_analysis.by_status(e.data)
    lost = statuses[statuses["order_status"].astype(str).isin(LOST)]
    share = lost["orders"].sum() / statuses["orders"].sum()
    return Insight(
        f"{percent(share)} of the orders were canceled or unavailable",
        VERIFIED,
        COUNT,
        f"{number(lost['orders'].sum())} of {number(statuses['orders'].sum())} orders have the "
        f"status canceled or unavailable. Their items are worth "
        f"{big_money(lost['item_value'].sum())}.",
        "These customers wanted to buy and got nothing.",
        "Part of this value is lost, and so is the cost of winning the customer.",
        "Record the reason for every cancellation.",
        "The data has no reasons. Unavailable orders have no items, so their value is unknown.",
    )


# ---------------------------------------------------------------- rules: customers, sellers
def _repeat(e: Evidence) -> Insight:
    found = customer_analysis.repeat_purchases(e.data)
    return Insight(
        f"{percent(found['repeat_share'])} of the customers ordered more than once",
        VERIFIED,
        COUNT,
        f"{number(found['repeat_customers'])} of {number(found['customers'])} customers came "
        f"back. Half of them did so within {number(found['median_days_between'])} days.",
        "Winning a new customer usually costs more than keeping one.",
        "With few repeat orders, growth depends on new customers."
        if found["repeat_share"] < 0.1
        else "Repeat orders are a relevant part of the business.",
        "Test an offer for a second purchase soon after the first delivery.",
        "Customers near the end of the data had little time to come back. Purchases outside "
        "this marketplace are unknown.",
    )


def _sellers(e: Evidence) -> Insight:
    ratings = e.sellers["rating"]
    rated = int((ratings != seller_analysis.NOT_RATED).sum())
    below = e.sellers[ratings == seller_analysis.BELOW]
    status = VERIFIED if len(below) else (NO_EFFECT if rated > 1 else OPEN)
    late = e.sellers["late_orders"].sum()
    title = {
        VERIFIED: f"{plural(len(below), 'seller')} deliver late more often than chance explains",
        NO_EFFECT: "No seller is clearly less punctual than the others",
        OPEN: "Too few sellers with enough deliveries to rate",
    }[status]
    return Insight(
        title,
        status,
        f"exact test per seller with Holm's correction; {_basis(e.tests['sellers'])}",
        f"{number(rated)} of {plural(len(e.sellers), 'seller')} have at least "
        f"{number(e.min_deliveries)} deliveries."
        + (
            f" The less punctual ones stand for {percent(below['late_orders'].sum() / late)} of "
            "all late orders of sellers."
            if len(below)
            else ""
        ),
        "Sellers decide when an order is handed over.",
        "A few sellers can be worked with directly, which is faster than a change for all."
        if len(below)
        else "This data does not point to single sellers as the source of late orders.",
        "Talk to these sellers first and look at their handling time."
        if len(below)
        else "Do not rank or punish sellers by their on-time share.",
        "Lateness belongs to the whole order. The carrier or another seller of the same order "
        "may be the reason.",
    )


def _seller_concentration(e: Evidence) -> Insight:
    share = top_share(e.sellers["item_value"], 0.1)
    count = max(1, round(len(e.sellers) * 0.1))
    return Insight(
        f"The top 10% of the sellers make {percent(share)} of the item value",
        VERIFIED,
        COUNT,
        f"{plural(count, 'seller')} of {number(len(e.sellers))} stand for this share.",
        "It shows how much the marketplace depends on a few partners.",
        "Losing one of them would be felt at once."
        if share >= 0.5
        else "The loss of a single seller would be limited.",
        "Agree on service levels with the largest sellers first.",
        "Item value of all orders, including canceled ones, as in the KPI views.",
    )


# ---------------------------------------------------------------- rules: products, payments
def _categories(e: Evidence) -> Insight:
    categories = product_analysis.by_category(e.data)
    top = categories.head(5)
    return Insight(
        f"The top {plural(len(top), 'category', 'categories')} bring "
        f"{percent(top['value_share'].sum())} of the item value",
        VERIFIED,
        COUNT,
        f"{join(top['category'])} lead {plural(len(categories), 'category', 'categories')}. "
        f"Freight costs {points(categories['freight_pct'].min())} to "
        f"{points(categories['freight_pct'].max())} of the item value, depending on the category.",
        "Stock, packaging and carriers can be chosen for the products that matter most.",
        "A problem in one of these categories affects much of the revenue.",
        "Check freight and packaging of the categories with the highest freight share.",
        "Prices as sold, without costs. The data says nothing about profit.",
    )


def _payments(e: Evidence) -> Insight:
    test, status = e.tests["installments"], _status(e.tests["installments"])
    top = product_analysis.by_payment_type(e.data).iloc[0]
    title = {
        VERIFIED: f"{'Larger' if test.effect > 0 else 'Smaller'} card payments are split into "
        "more installments",
        NO_EFFECT: "No clear link between installments and payment value",
        OPEN: "Too few card payments to compare installments",
    }[status]
    return Insight(
        title,
        status,
        _basis(test),
        f"The most used type by value is {top['payment_type']} with "
        f"{points(top['payment_value_pct'])} of the value and "
        f"{number(top['avg_installments'], 1)} installments on average.",
        "Installments change what customers can afford and when the money arrives.",
        "Fewer installments could reduce large purchases."
        if status == VERIFIED and test.effect > 0
        else "The number of installments says little about the size of a purchase.",
        "Keep installments for expensive products and test their effect before changing them."
        if status == VERIFIED and test.effect > 0
        else "Decide about installments by their cost.",
        "The data has no fees or interest. Whether customers would have bought without "
        "installments is unknown.",
    )


RULES = {
    "Delivery": (_punctuality, _promise, _stages, _reviews, _states, _freight, _distance),
    "Demand": (_demand, _service_trend, _regions, _lost_orders),
    "Customers and sellers": (_repeat, _sellers, _seller_concentration),
    "Products and payments": (_categories, _payments),
}


def generate_insights(evidence: Evidence) -> dict[str, list[Insight]]:
    """The insights of each topic."""
    return {topic: [rule(evidence) for rule in rules] for topic, rules in RULES.items()}


def generate_hypotheses(evidence: Evidence) -> list[Hypothesis]:
    """Possible reasons for what the tests support. Without support there is no hypothesis."""
    tests = evidence.tests

    def supported(name: str) -> bool:
        return tests[name].verdict == SUPPORTED

    found = []
    if supported("review") and tests["review"].effect < 0:
        found.append(
            Hypothesis(
                "Being late lowers the review score.",
                "Late orders have lower scores.",
                "Compare late and punctual orders of the same seller and route.",
            )
        )
    if supported("transit") and abs(tests["transit"].effect) > abs(tests["handling"].effect):
        found.append(
            Hypothesis(
                "The carrier, not the seller, causes most late orders.",
                "Late orders differ more in transit time than in handling time.",
                "Compare transit times of different carriers on the same route. The data does "
                "not name the carrier.",
            )
        )
    if supported("promise") and tests["promise"].effect < 0:
        found.append(
            Hypothesis(
                "Some orders are late only because too little time was promised.",
                "Less time was promised for late orders than for the others.",
                "Find out how the promised date is calculated and simulate a longer promise.",
            )
        )
    if supported("states") and supported("distance"):
        found.append(
            Hypothesis(
                "States are less punctual because they are farther from the sellers.",
                "Both state and distance are linked to delivery.",
                "Compare states at the same distance.",
            )
        )
    if supported("freight_days") and tests["freight_days"].effect > 0:
        found.append(
            Hypothesis(
                "Expensive freight is slow because the parcels travel far or are heavy.",
                "Freight and delivery time rise together.",
                "Compare orders of the same distance and weight.",
            )
        )
    if supported("installments") and tests["installments"].effect > 0:
        found.append(
            Hypothesis(
                "Installments make larger purchases possible.",
                "Larger card payments have more installments.",
                "Offer different numbers of installments to similar customers and compare.",
            )
        )
    margin = delivery_analysis.promise_accuracy(evidence.data)["days_vs_promise"].median()
    if margin <= -7:
        found.append(
            Hypothesis(
                "Long promises keep customers from ordering.",
                f"The typical order arrives {days(-margin)} before the promised date.",
                "Show a shorter date to some of the visitors and compare the sales.",
            )
        )
    return found
