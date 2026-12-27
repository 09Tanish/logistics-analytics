# Power BI model

The semantic model is in `powerbi/olist.SemanticModel` as text files (TMDL). It
imports the star schema of the [warehouse](DIMENSIONAL_MODEL.md) and the helper
view `order_measures`, which holds the [KPI definitions](KPIS.md). The model does
not define late, delivered or the delivery stages again.

The files contain no data. A saved `.pbix` file does: never commit one.

## Diagram

```mermaid
erDiagram
    Date     ||--o{ Orders   : "Date = Purchase date"
    Customer ||--o{ Orders   : "Customer key"
    Orders   ||--o{ Items    : "Order key"
    Orders   ||--o{ Payments : "Order key"
    Orders   ||--o{ Reviews  : "Order key"
    Seller   ||--o{ Items    : "Seller key"
    Product  ||--o{ Items    : "Product key"
```

## Tables

| Table | One row per | Source |
|---|---|---|
| `Orders` | order | `order_measures`, with columns of `fact_orders` and the person from `dim_customer` |
| `Items` | item within an order | `fact_order_items` |
| `Payments` | payment record of an order | `fact_payments` |
| `Reviews` | (review, order) pair | `fact_reviews` |
| `Customer` | customer ID of the source | `dim_customer` |
| `Seller` | seller | `dim_seller` |
| `Product` | product | `dim_product` |
| `Date` | calendar day, without gaps | `dim_date` |
| `Data source` | always one row (hidden) | the parameter `Warehouse schema` |
| `KPIs` | holds the measures only | none |

Every table and column has a description, which Power BI shows as a tooltip.
Hidden columns are keys, sort orders and the inputs of measures.

- **People and customers.** The source gives a new customer ID to nearly every
  order. `Person ID` identifies the person, so people are counted with it.
- **Order number of customer** counts the orders of a person by purchase time. Two
  orders at the same second are numbered by order ID. It covers all loaded data, so
  filters do not change it. "First order" means the first one in the data: an
  earlier order that the data lacks cannot be seen.
- **Missing values.** A missing state is `unknown`, as in the KPI views. Every other
  missing value stays blank, for example the delivery days of an order under way.
- **Exact numbers.** Money and delivery days are fixed decimals, so sums have no
  rounding errors.

## Relationships

All are active, one-to-many, and filter in one direction: from the "one" side to
the "many" side.

| From (many) | To (one) | Why |
|---|---|---|
| `Orders[Purchase date]` | `Date[Date]` | Every KPI by month uses the month of purchase |
| `Orders[Customer key]` | `Customer[Customer key]` | Customer state and city |
| `Items[Order key]` | `Orders[Order key]` | Date, customer and order filters reach the items |
| `Payments[Order key]` | `Orders[Order key]` | The same for payments |
| `Reviews[Order key]` | `Orders[Order key]` | The same for reviews |
| `Items[Seller key]` | `Seller[Seller key]` | Seller filters |
| `Items[Product key]` | `Product[Product key]` | Category filters |

**No ambiguous path.** There is exactly one path between any two tables. The
warehouse also stores customer and date keys on items and payments. They are
not loaded, because they would add a second path.

**No double counting.** Items, payments and reviews are never joined to each other:
each has its own table and meets the others only through `Orders`. Order totals are
already added up per order in the warehouse. A seller, product or payment type does
not filter `Orders` by itself. The measures switch that on where they need it
(`CROSSFILTER`), and an order then still counts once.

**No blank rows.** MySQL enforces a foreign key behind each of these relationships,
so every order, item, payment and review finds its partner. The blank row that Power BI
adds for unmatched keys cannot appear, as long as the warehouse is not rebuilt during
the refresh. Refresh after `olist-pipeline warehouse` has finished, and always refresh
all tables together: the keys are valid for one build only.

**The query of `Orders` checks its joins.** If one loses or doubles rows, the refresh
stops with an error.

## Dates

`Date` is the marked date table, and automatic date tables are off. **It filters by
date of purchase, never by date of delivery.** "Late orders in March" are orders
bought in March that arrived late, whenever that was. The calendar also covers
later days, such as delivery dates, so its last months can have no orders.

## Left out on purpose

- **Coordinates and zip codes** of customers and sellers: the pages have no maps,
  because map visuals send places to online services.
- **Other date roles** (approval, handover, delivery, estimate): each would need an
  inactive relationship and a second meaning of "month". `Promised days` and
  `Days vs promise` cover the comparison with the estimate.
- **Titles and comments of reviews**: the warehouse does not hold them.
- **Automatic sums.** Fields cannot be dropped on a visual as a sum or count. Use a
  measure, so that every number has one definition.
- **Errors as blanks.** Power BI can load a faulty value as a blank. This
  setting (`returnErrorValuesAsNull`) is not set.

## Add a column

1. Open the file of the table in `powerbi/olist.SemanticModel/definition/tables`. Close
   Power BI Desktop first: it does not read changes while the project is open.
2. In the query at the end, add the source column to the selected columns, to the types
   and to the names.
3. Add a `column` block with a description (`///`), the type, `summarizeBy: none` and
   `sourceColumn`, which is the new name. Indent with tabs. Hide it if only measures use it.
4. Open the project and refresh.

A new definition, for example another kind of "late", belongs in
`sql/warehouse/04_kpi_views.sql` first: see [KPIS.md](KPIS.md).
