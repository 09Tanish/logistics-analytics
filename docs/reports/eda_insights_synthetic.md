# EDA insights

**Dataset:** SYNTHETIC sample data (not real Olist data)

> ⚠️ This report was produced from the **synthetic** sample. Its numbers are random and say nothing about the real Olist business. It shows what the analysis does. Do not act on it.

Numbers and charts: [eda_report_synthetic.md](eda_report_synthetic.md).

- **Verified (8)**: counted in the complete data, or a difference that a test supports.
- **No effect found (8)**: the data gives no reason to act.
- **Too little data (0)**: the question stays open.
- **Hypotheses (2)**: possible reasons that this data cannot prove.

## Verified findings

### 69.1% of the delivered orders arrived on time

*Delivery. Basis: complete count of the data.*

- **What the data shows:** 108 of 349 delivered orders came after the promised date, on average 6.6 days late. Delivery took 17.5 days on average.
- **Why it matters:** The promised date is what the customer planned with.
- **Possible impact:** Late orders cause questions, refunds and lost trust.
- **Action to consider:** Set a target for the on-time share and follow it every month.
- **Limits:** Orders still under way are missing. The last months therefore look better than they are.

### The typical order arrives 6.0 days before the promised date

*Delivery. Basis: complete count of the data; Cliff's delta -0.73, p < 0.001 (Promised days, late against on time, 349 values): supported.*

- **What the data shows:** Half of the delivered orders arrive 6.0 days before the promised date or earlier. The median promise was 15.0 days for late orders and 28.0 days for the others.
- **Why it matters:** The promise decides whether an order counts as late, as much as the transport does.
- **Possible impact:** A promise that is too long may cost sales, one that is too short makes orders late.
- **Action to consider:** Compare promised and actual days per route and adjust the promises that are often broken.
- **Limits:** The data does not say how the promised date was calculated.

### Late orders differ from the others mostly in transit time

*Delivery. Basis: Cliff's delta 0.67, p < 0.001 (Transit time, late against on time, 349 values): supported; Cliff's delta 0.08, p = 1.000 (Handling time, late against on time, 349 values): not found.*

- **What the data shows:** Median transit: 19.7 days for late orders, 10.4 days for the others. Median handling: 2.9 days against 2.5 days.
- **Why it matters:** It shows which partner can shorten the delivery: the seller or the carrier.
- **Possible impact:** Work on the wrong stage costs money and changes little.
- **Action to consider:** Look at the carriers and routes with the longest transit first.
- **Limits:** A longer stage makes an order late by arithmetic. This finds the place, not the reason. Only orders with all four timestamps are included.

### The top 3 states place 35.2% of the orders

*Demand. Basis: complete count of the data.*

- **What the data shows:** SP, DF and CE lead with 141 of 400 orders from 11 states.
- **Why it matters:** It shows where delivery performance reaches the most customers.
- **Possible impact:** Demand is spread out, so no single region decides the result.
- **Action to consider:** Plan delivery for the whole country.
- **Limits:** The state of the delivery address. The number of inhabitants is not considered.

### 4.2% of the orders were canceled or unavailable

*Demand. Basis: complete count of the data.*

- **What the data shows:** 17 of 400 orders have the status canceled or unavailable. Their items are worth R$ 8,893.
- **Why it matters:** These customers wanted to buy and got nothing.
- **Possible impact:** Part of this value is lost, and so is the cost of winning the customer.
- **Action to consider:** Record the reason for every cancellation.
- **Limits:** The data has no reasons. Unavailable orders have no items, so their value is unknown.

### 17.1% of the customers ordered more than once

*Customers and sellers. Basis: complete count of the data.*

- **What the data shows:** 58 of 340 customers came back. Half of them did so within 185 days.
- **Why it matters:** Winning a new customer usually costs more than keeping one.
- **Possible impact:** Repeat orders are a relevant part of the business.
- **Action to consider:** Test an offer for a second purchase soon after the first delivery.
- **Limits:** Customers near the end of the data had little time to come back. Purchases outside this marketplace are unknown.

### The top 10% of the sellers make 13.4% of the item value

*Customers and sellers. Basis: complete count of the data.*

- **What the data shows:** 2 sellers of 25 stand for this share.
- **Why it matters:** It shows how much the marketplace depends on a few partners.
- **Possible impact:** The loss of a single seller would be limited.
- **Action to consider:** Agree on service levels with the largest sellers first.
- **Limits:** Item value of all orders, including canceled ones, as in the KPI views.

### The top 5 categories bring 60.2% of the item value

*Products and payments. Basis: complete count of the data.*

- **What the data shows:** telephony, garden_tools, perfumery, sports_leisure and computers_accessories lead 14 categories. Freight costs 3.1% to 5.2% of the item value, depending on the category.
- **Why it matters:** Stock, packaging and carriers can be chosen for the products that matter most.
- **Possible impact:** A problem in one of these categories affects much of the revenue.
- **Action to consider:** Check freight and packaging of the categories with the highest freight share.
- **Limits:** Prices as sold, without costs. The data says nothing about profit.

## No effect found

### No clear difference between the reviews of late and other orders

*Delivery. Basis: Cliff's delta 0.05, p = 1.000 (Review score, late against on time, 341 values): not found.*

- **What the data shows:** The mean score is 3.12 for late orders and 3.00 for orders on time (1 is worst, 5 is best).
- **Why it matters:** Reviews influence other customers and show how the service is felt.
- **Possible impact:** This data gives no reason to expect better reviews from fewer late orders.
- **Action to consider:** Look for other reasons behind low scores, such as the product or the seller.
- **Limits:** Not every order has a review, and unhappy customers may write more often. Late orders can also differ in other ways, so this does not prove a cause.

### No clear difference in punctuality between states

*Delivery. Basis: Cramér's V 0.13, p = 1.000 (Late share by customer state, 349 values): not found.*

- **What the data shows:** Lowest: MG with 47.6% on time (95% interval 28 to 68%, 21 deliveries). Highest: PE with 75.9% on time (95% interval 58 to 88%, 29 deliveries).
- **Why it matters:** A national average hides regions where the service is worse.
- **Possible impact:** Differences of this size also appear by chance.
- **Action to consider:** Do not rank states by these numbers.
- **Limits:** Only states with at least 10 deliveries are compared. Distance, products and sellers also differ between states.

### No clear link between freight cost and delivery performance

*Delivery. Basis: Cliff's delta 0.07, p = 1.000 (Freight, late against on time, 349 values): not found; Spearman's rho 0.00, p = 1.000 (Freight and delivery time, 349 values): not found.*

- **What the data shows:** The median freight is R$ 36.33 for late orders and R$ 32.17 for orders on time.
- **Why it matters:** Customers expect a better service for a higher price.
- **Possible impact:** This data does not show that a higher price buys a faster delivery.
- **Action to consider:** Compare carriers by price without expecting slower delivery from cheaper ones.
- **Limits:** Freight also depends on weight, size and distance. This is a link, not a cause.

### No clear link between distance and delivery time

*Delivery. Basis: Spearman's rho -0.07, p = 1.000 (Distance and delivery time, 156 values): not found.*

- **What the data shows:** Half of the orders travel 891 km or more from seller to customer.
- **Why it matters:** Distance is known when the order is placed, so a promise can take it into account.
- **Possible impact:** This data does not show that shorter distances make delivery faster.
- **Action to consider:** Look at handling and carriers before moving stock.
- **Limits:** Straight line between the middle points of two postcode areas, not the real route.

### Demand shows no clear trend

*Demand. Basis: Kendall's tau -0.10, p = 1.000 (Orders per month, 20 values): not found.*

- **What the data shows:** The typical change is -0.1 orders per month (95% interval -0.4 to 0.3) over 20 full months.
- **Why it matters:** Staff, stock and carrier contracts are planned from the expected demand.
- **Possible impact:** Planning with the current level is reasonable.
- **Action to consider:** Review the plan every quarter.
- **Limits:** With less than two years of data, a season can look like a trend. Months at the edge with few orders are left out.

### Delivery performance shows no clear trend

*Demand. Basis: Kendall's tau -0.10, p = 1.000 (On-time share per month, 20 values): not found; Kendall's tau -0.03, p = 1.000 (Delivery time per month, 20 values): not found.*

- **What the data shows:** The typical change per month is -0.2 percentage points in the on-time share and -0.03 days in the delivery time.
- **Why it matters:** A slow change is easy to miss in monthly numbers.
- **Possible impact:** Ups and downs between months are within the usual range.
- **Action to consider:** Do not react to a single weak month.
- **Limits:** Recent months miss their slowest orders, because these are still under way.

### No seller is clearly less punctual than the others

*Customers and sellers. Basis: exact test per seller with Holm's correction; Cramér's V 0.25, p = 1.000 (Late share by seller, 343 values): not found.*

- **What the data shows:** 21 of 25 sellers have at least 10 deliveries.
- **Why it matters:** Sellers decide when an order is handed over.
- **Possible impact:** This data does not point to single sellers as the source of late orders.
- **Action to consider:** Do not rank or punish sellers by their on-time share.
- **Limits:** Lateness belongs to the whole order. The carrier or another seller of the same order may be the reason.

### No clear link between installments and payment value

*Products and payments. Basis: Spearman's rho -0.02, p = 1.000 (Installments and payment value, 290 values): not found.*

- **What the data shows:** The most used type by value is credit_card with 70.6% of the value and 5.4 installments on average.
- **Why it matters:** Installments change what customers can afford and when the money arrives.
- **Possible impact:** The number of installments says little about the size of a purchase.
- **Action to consider:** Decide about installments by their cost.
- **Limits:** The data has no fees or interest. Whether customers would have bought without installments is unknown.

## Hypotheses

- **The carrier, not the seller, causes most late orders.** Late orders differ more in transit time than in handling time. *How to check:* Compare transit times of different carriers on the same route. The data does not name the carrier.
- **Some orders are late only because too little time was promised.** Less time was promised for late orders than for the others. *How to check:* Find out how the promised date is calculated and simulate a longer promise.

## Limits of all findings

- The data describes what happened, not why. No finding proves a cause.
- No effect found does not prove that there is none. Few rows can hide a small effect.
- It covers one marketplace and the months named in the report.
- Customers can appear with several orders, which the tests treat as independent.
- Costs, margins, carriers and marketing are not in the data.
