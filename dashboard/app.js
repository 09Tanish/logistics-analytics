// The sections of the page. Every number comes from the database: the page only chooses,
// sorts, counts listed rows and draws. docs/KPIS.md defines every view and column.

const periodText = (first, last) => (first === last ? month(first) : `${month(first)} to ${month(last)}`);

// ---------------------------------------------------------------- the period
function startFilter() {
  const [first, last] = [byId("first"), byId("last")];
  for (const select of [first, last]) {
    select.append(...months.map((value) => html("option", { value }, month(value))));
  }
  // If the months cross, the one that was not changed gives way.
  first.addEventListener("change", () =>
    change({ first: first.value, last: first.value > last.value ? first.value : last.value }));
  last.addEventListener("change", () =>
    change({ first: first.value > last.value ? last.value : first.value, last: last.value }));

  const years = [...new Set(months.map((value) => value.slice(0, 4)))];
  const choices = [["All", months],
    ...years.map((year) => [year, months.filter((value) => value.startsWith(year))]),
    ...[3, 6, 12].filter((number) => number < months.length)
      .map((number) => [`Last ${number} months`, months.slice(-number)])];
  byId("quick").append(...choices.map(([text, chosen]) =>
    button(text, () => change({ first: chosen[0], last: chosen.at(-1) }),
      { "data-first": chosen[0], "data-last": chosen.at(-1) })));
}

function drawFilter(overview) {
  byId("first").value = view.first;
  byId("last").value = view.last;
  for (const node of byId("quick").children) {
    const { first, last } = node.dataset;
    node.setAttribute("aria-pressed", first === view.first && last === view.last);
  }
  byId("period").textContent = `${amount(overview.orders, NOUNS.orders)}, `
    + `${day(overview.first_order_date)} to ${day(overview.last_order_date)}`;
}

// ---------------------------------------------------------------- sections
const table = (() => {
  const tables = new Map();
  /** Fill the table of a KPI view, or fill it again. */
  return (name, rows, options) => {
    if (!tables.has(name)) {
      const file = () => fileName(name.replaceAll("_", "-"));
      tables.set(name, dataTable(tablePlace(name), { file, ...options }));
    }
    tables.get(name)(rows);
  };
})();

function drawOverview(overview) {
  const o = overview;
  const late = amount(o.late_orders, ["late order", "late orders"]);
  const tiles = [
    ["on_time_pct", "On-time delivery", "", { is_delivered: "1" },
      `of ${amount(o.delivered_orders, ["delivered order", "delivered orders"])}; `
      + `${whole(o.late_orders)} arrived after the estimated date`],
    ["orders", "Orders", "", {}, `${whole(o.delivered_orders)} of them delivered`],
    ["avg_delivery_days", "Delivery time", " days", { is_delivered: "1" },
      "average from purchase to delivery"],
    ["avg_days_late", "Delay", " days", { is_late: "1" }, `average of ${late}`],
    ["freight_pct", "Freight", "", {},
      `of the item value: ${reais(o.freight_value)} of ${reais(o.item_value)}`],
    ["avg_review_score", "Review score", " of 5", {},
      `average of ${amount(o.reviews, ["review", "reviews"])}`],
  ];
  byId("tiles").replaceChildren(...tiles.map(([column, label, unit, filters, note], index) =>
    html("div", index ? {} : { class: "hero" },
      html("dt", {}, button(label, () => change({ show: "orders", filters }),
        { "aria-haspopup": "dialog" })),
      html("dd", { class: "value" }, html("b", { "data-column": column },
        format(column, o[column])), o[column] === null ? "" : unit),
      html("dd", {}, note))));
  const totals = html("table", {}, html("tbody", {}, ...Object.entries(o).map(([column, value]) =>
    html("tr", { "data-column": column }, html("th", { scope: "row" }, heading(column)),
      html("td", { class: "number" }, format(column, value))))));
  tablePlace("kpi_overview").replaceChildren(scrollBox("All totals", totals));
}

const delivery = (row) => [
  [percent(row.on_time_pct), "on time"],
  [whole(row.delivered_orders), "delivered"],
  [whole(row.late_orders), "late"],
];

let trend = "on_time_pct";
const TRENDS = {
  on_time_pct: ["On time", "share of deliveries on time", percent],
  late_orders: ["Late orders", "delivered and late orders", whole],
  avg_delivery_days: ["Delivery time", "average days from purchase to delivery", days],
  avg_days_late: ["Delay", "average delay of the late orders in days", days],
};

function drawTrend(overview) {
  const rows = kpiRows("kpi_by_month");
  const [, text, show] = TRENDS[trend];
  const values = rows.map((row) => row[trend]).filter((value) => value !== null);
  const isCount = trend === "late_orders";
  chart(monthChart, "trend", {
    label: `Chart: ${text}, by month of purchase.`,
    rows,
    empty: isCount || values.length ? ""
      : `No ${trend === "avg_days_late" ? "late orders" : "deliveries"} in these months.`,
    most: trend === "on_time_pct" ? 100
      : Math.max(...(isCount ? rows.map((row) => row.delivered_orders) : values)),
    unit: trend === "on_time_pct" ? "%" : "",
    isCount,
    right: isCount ? 12 : 80,
    legend: isCount ? [[1, "Delivered"], [2, "Late"]] : [],
    plot: isCount
      ? columnPlot(rows, (row) => [[row.late_orders, 2], [row.delivered_orders, 1]])
      : linePlot(rows, trend, overview[trend], show),
    describe: (row) => [...delivery(row),
      [days(row.avg_delivery_days), "delivery time"], [days(row.avg_days_late), "delay"]],
    open: behind("kpi_by_month"),
  });
  table("kpi_by_month", rows, {
    label: "KPIs by month", noun: ["month", "months"], open: behind("kpi_by_month"),
  });
}

function drawLate() {
  const rows = kpiRows("kpi_by_delivery_result").sort((a, b) => a.sort_order - b.sort_order);
  const results = {
    rows,
    title: (row) => words(row.delivery_result),
    colour: (row) => (row.delivery_result.endsWith("late") ? 2 : 1),
    describe: (row) => [
      [whole(row.orders), "orders"],
      [whole(row.reviews), "reviews"],
      [hundredth(row.avg_review_score), "average score"],
    ],
    open: behind("kpi_by_delivery_result"),
  };
  chart(barChart, "results", {
    ...results, column: "orders", label: "Bars: orders per delivery result.",
  });
  chart(barChart, "reviews", {
    ...results, column: "avg_review_score", max: 5,
    label: "Bars: average review score per delivery result, on a scale up to 5.",
  });
  table("kpi_by_delivery_result", rows, {
    label: "KPIs by delivery result", noun: ["result", "results"],
    open: behind("kpi_by_delivery_result"),
  });
}

const STAGES = [
  ["avg_approval_days", "Approval", "stage-1"],
  ["avg_handling_days", "Handling", "stage-2"],
  ["avg_transit_days", "Transport", "stage-3"],
];

function drawStages() {
  const rows = kpiRows("kpi_delivery_stages_by_month");
  const parts = (row) => {
    let end = 0;
    return STAGES.map(([column, , colour]) => [end += row[column], colour]);
  };
  const most = Math.max(...rows.map((row) => parts(row).at(-1)[0]));
  chart(monthChart, "stages", {
    label: "Stacked columns: average days for approval, handling and transport per month.",
    rows,
    empty: most ? "" : "No deliveries in these months.",
    most,
    legend: STAGES.map(([, name, colour]) => [colour, name]),
    plot(drawing, x, y, band) {
      columnPlot(rows, parts)(drawing, x, y, band);
      // The names again beside the last column, kept apart where a stage is thin.
      let lowest = Infinity, from = 0;
      parts(rows.at(-1)).forEach(([end], index) => {
        lowest = Math.min(lowest - 14, y((from + end) / 2) + 4);
        from = end;
        if (rows.at(-1).measured_orders) {
          drawing.append(svg("text", { x: x(rows.length - 0.5) + 8, y: lowest }, STAGES[index][1]));
        }
      });
    },
    describe: (row) => [
      ...STAGES.map(([column, name, colour]) =>
        [days(row[column]), name.toLowerCase(), colour]).reverse(),
      [whole(row.measured_orders), "orders"],
    ],
    open: behind("kpi_by_month"),
  });
  table("kpi_delivery_stages_by_month", rows, {
    label: "Delivery stages by month", noun: ["month", "months"], open: behind("kpi_by_month"),
  });
}

// How states and sellers can be compared.
const METRICS = {
  on_time_pct: ["On time", percent],
  late_orders: ["Late orders", whole],
  orders: ["Orders", whole],
  avg_delivery_days: ["Delivery time", days],
  avg_handling_days: ["Handling time", days],
  item_value: ["Item value", reais],
};
const STATE_METRICS = ["on_time_pct", "late_orders", "orders", "avg_delivery_days", "item_value"];
const SELLER_METRICS = ["on_time_pct", "late_orders", "orders", "avg_handling_days", "item_value"];
const TOP = 10;
const chosen = { states: STATE_METRICS[0], sellers: SELLER_METRICS[0], all: false };

const compared = (name, rows) => {
  const column = chosen[name];
  return {
    label: `Bars: ${METRICS[column][0].toLowerCase()} of ${name}, largest first.`,
    rows: ranked(rows, column),
    column,
    show: METRICS[column][1],
    max: column === "on_time_pct" ? 100 : undefined,
    colour: () => (column === "late_orders" ? 2 : 1),
  };
};

function drawStates() {
  const rows = kpiRows("kpi_by_customer_state");
  chart(barChart, "states", {
    ...compared("states", rows),
    title: (row) => state(row.customer_state),
    describe: (row) => [...delivery(row), [whole(row.orders), "orders"],
      [days(row.avg_delivery_days), "delivery time"], [reais(row.item_value), "item value"]],
    open: behind("kpi_by_customer_state"),
  });
  table("kpi_by_customer_state", rows, {
    label: "KPIs by customer state", noun: ["state", "states"], sortBy: "orders",
    open: behind("kpi_by_customer_state"),
  });
}

function drawSellers() {
  const rows = kpiRows("kpi_by_seller");
  const options = compared("sellers", rows);
  chart(barChart, "sellers", {
    ...options,
    rows: chosen.all ? options.rows : options.rows.slice(0, TOP),
    title: (row) => `${shortId(row.seller_id)} (${row.seller_state})`,
    describe: (row) => [...delivery(row), [whole(row.orders), "orders"],
      [days(row.avg_handling_days), "handling time"], [reais(row.item_value), "item value"]],
    open: behind("kpi_by_seller"),
  });
  const more = byId("more");
  more.hidden = rows.length <= TOP;
  more.textContent = chosen.all ? `Show only the first ${TOP}` : `Show all ${rows.length} sellers`;
  table("kpi_by_seller", rows, {
    label: "KPIs by seller", noun: ["seller", "sellers"], sortBy: "orders", searches: true,
    open: behind("kpi_by_seller"),
  });
}

function drawStatus() {
  const rows = ranked(kpiRows("kpi_by_order_status"), "orders");
  chart(barChart, "status", {
    label: "Bars: share of orders per status, largest first.",
    rows,
    title: (row) => words(row.order_status),
    column: "orders_pct",
    max: 100,
    describe: (row) => [
      [percent(row.orders_pct), "of all orders"],
      [whole(row.orders), "orders"],
    ],
    open: behind("kpi_by_order_status"),
  });
  const shown = months.filter((value) => inPeriod(view, value));
  const counts = shown.map((value) => new Map(
    kpiRows("kpi_by_order_status", { first: value, last: value })
      .map((row) => [row.order_status, row.orders])));
  chart(heatTable, "status-months", {
    label: "Orders by status and month",
    months: shown,
    rows: rows.map(({ order_status: name }) => [words(name), counts.map((map) => map.get(name))]),
    open: (row, column) => change({ show: "orders", filters: {
      order_status: rows[row].order_status, calendar_month: shown[column],
    } }),
  });
  table("kpi_by_order_status", rows, {
    label: "KPIs by order status", noun: ["status", "statuses"], sortBy: "orders",
    open: behind("kpi_by_order_status"),
  });
}

function drawRoutes() {
  table("kpi_by_route", kpiRows("kpi_by_route"), {
    label: "KPIs by route", noun: ["route", "routes"], sortBy: "orders", searches: true,
    open: behind("kpi_by_route"),
  });
}

function drawCategories() {
  const rows = kpiRows("kpi_by_category");
  chart(barChart, "categories", {
    label: "Bars: item value per product category, largest first.",
    rows: ranked(rows, "item_value"),
    title: (row) => words(row.category),
    column: "item_value",
    show: reais,
    describe: (row) => [
      [reais(row.item_value), "item value"],
      [whole(row.items), "items"],
      [whole(row.orders), "orders"],
      [percent(row.freight_pct), "freight share"],
    ],
    open: behind("kpi_by_category"),
  });
  table("kpi_by_category", rows, {
    label: "KPIs by category", noun: ["category", "categories"], sortBy: "item_value",
    open: behind("kpi_by_category"),
  });
}

function drawPayments() {
  const rows = kpiRows("kpi_by_payment_type");
  chart(barChart, "payments", {
    label: "Bars: share of the payment value per payment type, largest first.",
    rows: ranked(rows, "payment_value_pct"),
    title: (row) => words(row.payment_type),
    column: "payment_value_pct",
    max: 100,
    describe: (row) => [
      [percent(row.payment_value_pct), "of the payment value"],
      [reais(row.payment_value), "paid"],
      [whole(row.payments), "payments"],
    ],
    open: behind("kpi_by_payment_type"),
  });
  table("kpi_by_payment_type", rows, {
    label: "KPIs by payment type", noun: ["payment type", "payment types"],
    sortBy: "payment_value", open: behind("kpi_by_payment_type"),
  });
}

/** The smallest and largest value of a column, where the text of a section names them. */
function drawRanges() {
  for (const node of document.querySelectorAll("[data-range]")) {
    const [name, column] = node.dataset.range.split(" ");
    const values = kpiRows(name).map((row) => row[column]);
    const [least, most] = [Math.min(...values), Math.max(...values)].map(whole);
    node.textContent = least === most ? least : `${least} to ${most}`;
  }
}

/** What does not depend on the period: the run and its checks. */
function drawRun() {
  const { total, passed, failed, warnings } = data.checks;
  const [date, time] = data.run_finished_at_utc.split("T");
  byId("run").append(icon("good"),
    `Last run: ${day(date)}, ${time.slice(0, 5)} UTC, on ${data.database}. `
    + `Of ${total} data checks, ${failed} failed and ${warnings} gave a warning.`);

  const shares = [["good", passed], ["warning", warnings]].map(([kind, count]) => {
    const share = html("span", { class: `back-${kind}` });
    share.style.flexGrow = count;
    return share;
  });
  chartPlace("checks").append(
    html("div", { class: "segments", "aria-hidden": "true" }, ...shares),
    html("ul", { class: "legend" }, html("li", {}, icon("good"), `${passed} passed`),
      html("li", {}, icon("warning"), `${warnings} with a warning`),
      html("li", {}, `${failed} failed`)));
  if (data.warnings.length) {
    dataTable(tablePlace("warnings"), {
      label: "Warnings of the data checks", noun: ["warning", "warnings"], sortBy: "violations",
      file: () => "synthetic-warnings",
    })(data.warnings);
  } else {
    tablePlace("warnings").append(nothing("No check gave a warning."));
  }
}

// ---------------------------------------------------------------- draw
const SECTIONS = {
  overview: drawOverview, trend: drawTrend, late: drawLate, stages: drawStages,
  states: drawStates, sellers: drawSellers, status: drawStatus, routes: drawRoutes,
  categories: drawCategories, payments: drawPayments,
};

/** Draw one part of the page. If that fails, it says so and the other parts still work. */
function drawPart(id, draw) {
  const part = byId(id);
  let failed = false;
  try {
    draw();
  } catch (error) {
    console.error(error);
    failed = true;
  }
  part.classList.toggle("broken", failed);
  if (failed && !part.querySelector(".failed")) {
    part.append(html("p", { class: "failed", role: "alert" },
      "This part could not be drawn: its data is missing or damaged."));
  }
}

let drawnPeriod;

function draw() {
  const period = `${view.first}/${view.last}`;
  if (period !== drawnPeriod) {
    drawnPeriod = period;
    const [overview] = kpiRows("kpi_overview");
    drawFilter(overview);
    for (const [id, drawSection] of Object.entries(SECTIONS)) {
      drawPart(id, () => drawSection(overview));
    }
    drawRanges();
  }
  drawDetails();
}

function start() {
  const main = document.querySelector("main"), filter = document.querySelector(".filter");
  try {
    load();
    main.hidden = false; // the charts measure the width they have
    filter.hidden = false;
    // The bar with the period stays below the notice, however many lines that has.
    const notice = document.querySelector(".notice");
    new ResizeObserver(() => document.documentElement.style
      .setProperty("--notice", `${notice.offsetHeight}px`)).observe(notice);

    startFilter();
    startDetails();
    choice(toolPlace("trend"), "trend-by", "Show by month",
      Object.entries(TRENDS).map(([column, [text]]) => [column, text]), (column) => {
        trend = column;
        drawTrend(kpiRows("kpi_overview")[0]);
      });
    for (const [name, columns, redraw] of [
      ["states", STATE_METRICS, drawStates], ["sellers", SELLER_METRICS, drawSellers],
    ]) {
      choice(toolPlace(name), `${name}-by`, `Compare ${name} by`,
        columns.map((column) => [column, METRICS[column][0]]), (column) => {
          chosen[name] = column;
          redraw();
        });
    }
    byId("more").addEventListener("click", () => {
      chosen.all = !chosen.all;
      drawSellers();
    });
    drawRun();
    view = askedView();
    draw();
    addEventListener("hashchange", () => {
      view = askedView();
      draw();
    });
    byId("loading").remove();
  } catch (error) {
    console.error(error);
    main.hidden = true; // no half-drawn dashboard
    filter.hidden = true;
    byId("loading").remove();
    byId("reason").textContent = `The data inside this page is missing or damaged. (${error.message})`;
    byId("again").addEventListener("click", () => location.reload());
    byId("problem").hidden = false;
  }
}

start();
