// Draws the dashboard from the data inside the page: no libraries, no requests.
// docs/KPIS.md defines every view and column shown here.
"use strict";

const data = JSON.parse(document.getElementById("data").textContent);
const { kpis } = data;
const overview = kpis.kpi_overview[0];

// ---------------------------------------------------------------- formats
// The views round once. Numbers appear with the digits they have there.
const digits = (places) => {
  const options = { minimumFractionDigits: places, maximumFractionDigits: places };
  const { format } = new Intl.NumberFormat("en-US", options);
  return (value) => (value === null ? "–" : format(value));
};
const whole = digits(0);
const tenth = digits(1);
const hundredth = digits(2);
const percent = (value) => (value === null ? "–" : `${tenth(value)}%`);
const reais = (value) => `R$\u00a0${whole(value)}`; // stays on one line

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const month = (value) => `${MONTHS[value.slice(5, 7) - 1]} ${value.slice(0, 4)}`; // 2017-01
const day = (value) => `${Number(value.slice(8, 10))} ${month(value)}`; // 2017-01-31

const plain = (value) => value;
const words = (value) => (value.charAt(0).toUpperCase() + value.slice(1))
  .replaceAll("_", " ").replace(/^Pc /, "PC ");
const shortId = (value) => `${value.slice(0, 8)}…`;

const STATES = {
  AC: "Acre", AL: "Alagoas", AM: "Amazonas", AP: "Amapá", BA: "Bahia", CE: "Ceará",
  DF: "Distrito Federal", ES: "Espírito Santo", GO: "Goiás", MA: "Maranhão",
  MG: "Minas Gerais", MS: "Mato Grosso do Sul", MT: "Mato Grosso", PA: "Pará",
  PB: "Paraíba", PE: "Pernambuco", PI: "Piauí", PR: "Paraná", RJ: "Rio de Janeiro",
  RN: "Rio Grande do Norte", RO: "Rondônia", RR: "Roraima", RS: "Rio Grande do Sul",
  SC: "Santa Catarina", SE: "Sergipe", SP: "São Paulo", TO: "Tocantins",
};
const state = (code) => (STATES[code] ? `${STATES[code]} (${code})` : words(code));

// Heading and format of every column.
const COLUMNS = {
  first_order_date: ["First order", day],
  last_order_date: ["Last order", day],
  calendar_month: ["Month", month],
  customer_state: ["Customer state", state],
  seller_state: ["Seller state", state],
  seller_id: ["Seller", shortId],
  category: ["Category", words],
  delivery_result: ["Delivery", words],
  payment_type: ["Payment type", words],
  order_status: ["Status", words],
  orders: ["Orders", whole],
  delivered_orders: ["Delivered", whole],
  late_orders: ["Late", whole],
  measured_orders: ["Measured orders", whole],
  orders_pct: ["Share of orders", percent],
  on_time_pct: ["On time", percent],
  avg_delivery_days: ["Delivery time (avg. days)", hundredth],
  avg_days_late: ["Delay (avg. days)", hundredth],
  avg_approval_days: ["Approval (avg. days)", hundredth],
  avg_handling_days: ["Handling (avg. days)", hundredth],
  avg_transit_days: ["Transport (avg. days)", hundredth],
  items: ["Items", whole],
  item_value: ["Item value (R$)", hundredth],
  freight_value: ["Freight (R$)", hundredth],
  freight_pct: ["Freight share", percent],
  avg_item_weight_g: ["Item weight (avg. g)", whole],
  reviews: ["Reviews", whole],
  avg_review_score: ["Review score (avg.)", hundredth],
  payments: ["Payments", whole],
  payment_value: ["Payment value (R$)", hundredth],
  payment_value_pct: ["Share of value", percent],
  avg_installments: ["Installments (avg.)", hundredth],
  description: ["Check", plain],
  violations: ["Records", whole],
};

// ---------------------------------------------------------------- elements
const build = (node, attributes, children) => {
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children); // text stays text and is never read as HTML
  return node;
};
const html = (tag, attributes = {}, ...children) =>
  build(document.createElement(tag), attributes, children);
const svg = (tag, attributes = {}, ...children) =>
  build(document.createElementNS("http://www.w3.org/2000/svg", tag), attributes, children);
const chartPlace = (name) => document.querySelector(`[data-chart="${name}"]`);

const icon = (kind) =>
  svg("svg", { class: "status", viewBox: "0 0 16 16", "aria-hidden": "true" },
    ...(kind === "good"
      ? [svg("circle", { class: "fill-good", cx: 8, cy: 8, r: 8 }),
        svg("path", { class: "tick", d: "M4.5 8.5l2.5 2.5l4.5 -5.5" })]
      : [svg("path", { class: "fill-warning", d: "M8 1l7.5 14h-15z" }),
        svg("path", { class: "bang", d: "M8 6v4.5M8 12.7v0" })]));

// ---------------------------------------------------------------- tooltip
const tooltip = html("div", { class: "tooltip", hidden: "" });

/** `lines` are [value, label, series number or nothing]; x and y are window positions. */
function showTooltip(title, lines, x, y) {
  tooltip.replaceChildren(html("strong", {}, title), ...lines.map(([value, label, series]) => {
    const line = html("div", {}, html("strong", {}, value), ` ${label}`);
    if (series) line.prepend(html("span", { class: `key back-${series}` }));
    return line;
  }));
  tooltip.hidden = false;
  const { width, height } = tooltip.getBoundingClientRect();
  const { clientWidth, clientHeight } = document.documentElement;
  const left = x + 14 + width > clientWidth - 8 ? x - 14 - width : x + 14;
  const top = Math.min(y - height / 2, clientHeight - height - 8);
  const highest = document.querySelector(".notice").offsetHeight + 8;
  // Placed on the page, not in the window, so that it scrolls with its chart.
  tooltip.style.left = `${scrollX + Math.max(8, left)}px`;
  tooltip.style.top = `${scrollY + Math.max(highest, top)}px`;
}

/**
 * Point at, touch or focus `target` to read one of its items; the arrow keys
 * move on. `select(index, x, y)` marks an item; -1 means none, and there is no
 * position when a key was used.
 */
function explore(target, length, itemAt, select) {
  let current = -1;
  const go = (index, x, y) => {
    current = index;
    tooltip.hidden = true;
    select(index, x, y);
  };
  const point = (event) => go(itemAt(event), event.clientX, event.clientY);
  target.tabIndex = 0;
  target.addEventListener("pointermove", point);
  target.addEventListener("pointerdown", point);
  target.addEventListener("pointercancel", () => go(-1));
  target.addEventListener("pointerleave", (event) => {
    if (event.pointerType !== "touch") go(-1); // a tap keeps its tooltip
  });
  target.addEventListener("blur", () => go(-1));
  target.addEventListener("focus", () => {
    if (target.matches(":focus-visible")) go(0);
  });
  target.addEventListener("keydown", (event) => {
    const next = {
      ArrowRight: current + 1, ArrowDown: current + 1, ArrowLeft: current - 1,
      ArrowUp: current - 1, Home: 0, End: length - 1,
    }[event.key];
    if (event.key === "Escape") go(-1);
    if (next === undefined) return;
    event.preventDefault();
    go(Math.max(0, Math.min(next, length - 1)));
  });
}

// ---------------------------------------------------------------- charts over months
const CHART = { height: 250, top: 22, right: 80, bottom: 40, left: 44 };

/**
 * The frame of a chart with one position per row. `plot(chart, x, y, band)`
 * draws the data and `describe(row)` returns the tooltip lines.
 */
function monthChart({ name, label, rows, max, step, unit, plot, describe }) {
  const box = html("div", { class: "plot", role: "group", "aria-label": label });
  chartPlace(name).append(box);
  const { height, top, right, bottom, left } = CHART;
  const y = (value) => height - bottom - ((height - top - bottom) * value) / max;
  let x, band, marker, drawn;

  const draw = () => {
    drawn = box.clientWidth;
    band = (drawn - left - right) / rows.length;
    x = (index) => left + band * (index + 0.5);
    marker = svg("g");
    const chart = svg("svg", { width: drawn, height, "aria-hidden": "true" }, marker);
    for (let value = 0; value <= max; value += step) {
      const line = { x1: left, x2: drawn - right, y1: y(value), y2: y(value) };
      chart.append(
        svg("line", { class: value ? "grid" : "axis", ...line }),
        svg("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end" }, `${value}${unit}`),
      );
    }
    rows.forEach((row, index) => {
      const [name, year] = month(row.calendar_month).split(" ");
      if (!["Jan", "Apr", "Jul", "Oct"].includes(name)) return;
      const place = { x: x(index), "text-anchor": "middle" };
      chart.append(svg("text", { ...place, y: height - bottom + 17 }, name));
      if (name === "Jan") chart.append(svg("text", { ...place, y: height - bottom + 33 }, year));
    });
    plot(chart, x, y, band);
    box.replaceChildren(chart);
  };
  draw();
  new ResizeObserver(() => {
    if (box.clientWidth !== drawn) draw();
  }).observe(box);

  const itemAt = (event) => {
    const index = Math.floor((event.clientX - box.getBoundingClientRect().left - left) / band);
    return Math.max(0, Math.min(index, rows.length - 1));
  };
  explore(box, rows.length, itemAt, (index, clientX, clientY) => {
    marker.replaceChildren();
    if (index < 0) return;
    const { left: boxLeft, top: boxTop } = box.getBoundingClientRect();
    marker.append(svg("rect", {
      class: "band", x: x(index) - band / 2, y: top, width: band, height: height - top - bottom,
    }));
    const row = rows[index];
    showTooltip(month(row.calendar_month), describe(row),
      clientX ?? boxLeft + x(index), clientY ?? boxTop + height / 2);
  });
}

function onTimeChart() {
  const rows = kpis.kpi_by_month;
  const average = overview.on_time_pct;
  monthChart({
    name: "on-time",
    label: `Line chart: share of deliveries on time per month. All months: ${percent(average)}.`,
    rows,
    max: 100,
    step: 25,
    unit: "%",
    plot(chart, x, y) {
      const end = x(rows.length - 0.5);
      chart.append(
        svg("line", { class: "average", x1: CHART.left, x2: end, y1: y(average), y2: y(average) }),
        svg("text", { x: end + 8, y: y(average) - 2 }, "All months"),
        svg("text", { class: "strong", x: end + 8, y: y(average) + 13 }, percent(average)),
      );
      // A month without deliveries has no value: the line stops and starts again.
      const parts = [[]];
      rows.forEach(({ on_time_pct: value }, index) => {
        if (value === null) parts.push([]);
        else parts.at(-1).push([x(index), y(value)]);
      });
      for (const part of parts.filter(({ length }) => length)) {
        const line = `M${part.join("L")}`;
        chart.append(
          svg("path", { class: "wash", d: `${line}L${part.at(-1)[0]},${y(0)}L${part[0][0]},${y(0)}Z` }),
          svg("path", { class: "line", d: `${line}h0` }),
        );
      }
      const values = rows.map((row) => row.on_time_pct);
      const known = values.filter((value) => value !== null);
      for (const [value, offset] of [[Math.max(...known), -11], [Math.min(...known), 19]]) {
        const place = x(values.indexOf(value));
        chart.append(
          svg("circle", { class: "dot", cx: place, cy: y(value), r: 5 }),
          svg("text", { class: "strong", x: place, y: y(value) + offset, "text-anchor": "middle" },
            percent(value)),
        );
      }
    },
    describe: (row) => [
      [percent(row.on_time_pct), "on time"],
      [whole(row.delivered_orders), "delivered"],
      [whole(row.late_orders), "late"],
    ],
  });
}

const STAGES = [
  ["avg_approval_days", "Approval"],
  ["avg_handling_days", "Handling"],
  ["avg_transit_days", "Transport"],
];

function stageChart() {
  const rows = kpis.kpi_delivery_stages_by_month;
  const total = (row) => STAGES.reduce((sum, [column]) => sum + row[column], 0);
  chartPlace("stages").append(html("ul", { class: "legend" }, ...STAGES.map(([, name], index) =>
    html("li", {}, html("span", { class: `back-${index + 1}` }), name))));
  monthChart({
    name: "stages",
    label: "Stacked columns: average days for approval, handling and transport per month.",
    rows,
    max: Math.ceil(Math.max(...rows.map(total)) / 5) * 5,
    step: 5,
    unit: "",
    plot(chart, x, y, band) {
      const width = Math.min(24, band * 0.7);
      rows.forEach((row, index) => {
        let below = 0;
        STAGES.forEach(([column], stage) => {
          const isTop = stage === STAGES.length - 1;
          const from = y(below);
          below += row[column];
          const height = from - y(below) - (isTop ? 0 : 2); // a gap between the stages
          if (height <= 0) return;
          const radius = isTop ? Math.min(4, height, width / 2) : 0;
          chart.append(svg("path", {
            class: `fill-${stage + 1}`,
            d: `M${x(index) - width / 2},${from}v${radius - height}q0,${-radius} ${radius},${-radius}`
              + `h${width - 2 * radius}q${radius},0 ${radius},${radius}v${height - radius}z`,
          }));
        });
      });
      // The names again beside the last column, kept apart where a stage is thin.
      let below = 0, lowest = Infinity;
      STAGES.forEach(([column, name]) => {
        const days = rows.at(-1)[column];
        lowest = Math.min(lowest - 14, y(below + days / 2) + 4);
        below += days;
        chart.append(svg("text", { x: x(rows.length - 0.5) + 8, y: lowest }, name));
      });
    },
    describe: (row) => [
      ...STAGES.map(([column, name], index) =>
        [`${hundredth(row[column])} days`, name.toLowerCase(), index + 1]).reverse(),
      [whole(row.measured_orders), "orders"],
    ],
  });
}

// ---------------------------------------------------------------- bars
/** One bar per row of `column`. A bar of the value `max` fills the width. */
function barChart({ name, label, rows, title, column, max, format = COLUMNS[column][1], describe }) {
  const longest = max ?? Math.max(...rows.map((row) => row[column]));
  const values = rows.map((row) => format(row[column]));
  const room = Math.max(...values.map(({ length }) => length)) + 2;
  const items = rows.map((row, index) => {
    const bar = html("span", { class: "bar" });
    bar.style.width = `calc((100% - ${room}ch) * ${row[column] / longest})`;
    return html("li", {}, title(row),
      html("span", { class: "track" }, bar, html("span", { class: "value" }, values[index])));
  });
  const box = html("div", { class: "plot", role: "group", "aria-label": label },
    html("ul", { class: "bars" }, ...items));
  chartPlace(name).append(box);
  const itemAt = ({ clientY }) =>
    items.findIndex((item) => clientY < item.getBoundingClientRect().bottom);
  explore(box, items.length, itemAt, (index, clientX, clientY) => {
    items.forEach((item, position) => item.classList.toggle("active", position === index));
    if (index < 0) return;
    const { left, top, width, height } = items[index].getBoundingClientRect();
    showTooltip(title(rows[index]), describe(rows[index]),
      clientX ?? left + width / 2, clientY ?? top + height / 2);
  });
}

/** Largest value first, rows without a value last. */
const ranked = (rows, column) =>
  [...rows].sort((a, b) => (b[column] ?? -Infinity) - (a[column] ?? -Infinity));

function barCharts() {
  barChart({
    name: "states",
    label: "Bars: share of deliveries on time per customer state, best first.",
    rows: ranked(kpis.kpi_by_customer_state, "on_time_pct"),
    title: (row) => state(row.customer_state),
    column: "on_time_pct",
    max: 100,
    describe: (row) => [
      [percent(row.on_time_pct), "on time"],
      [whole(row.delivered_orders), "delivered"],
      [whole(row.late_orders), "late"],
      [`${hundredth(row.avg_delivery_days)} days`, "delivery time"],
    ],
  });
  barChart({
    name: "categories",
    label: "Bars: item value per product category, largest first.",
    rows: ranked(kpis.kpi_by_category, "item_value"),
    title: (row) => words(row.category),
    column: "item_value",
    format: reais,
    describe: (row) => [
      [reais(row.item_value), "item value"],
      [whole(row.items), "items"],
      [whole(row.orders), "orders"],
      [percent(row.freight_pct), "freight share"],
    ],
  });
  const results = {
    rows: kpis.kpi_by_delivery_result,
    title: (row) => words(row.delivery_result),
    describe: (row) => [
      [whole(row.orders), "orders"],
      [whole(row.reviews), "reviews"],
      [hundredth(row.avg_review_score), "average score"],
    ],
  };
  barChart({
    ...results, name: "results", column: "orders", label: "Bars: orders per delivery result.",
  });
  barChart({
    ...results, name: "reviews", column: "avg_review_score", max: 5,
    label: "Bars: average review score per delivery result, on a scale up to 5.",
  });
  barChart({
    name: "payments",
    label: "Bars: share of the payment value per payment type, largest first.",
    rows: ranked(kpis.kpi_by_payment_type, "payment_value_pct"),
    title: (row) => words(row.payment_type),
    column: "payment_value_pct",
    max: 100,
    describe: (row) => [
      [percent(row.payment_value_pct), "of the payment value"],
      [reais(row.payment_value), "paid"],
      [whole(row.payments), "payments"],
    ],
  });
  barChart({
    name: "status",
    label: "Bars: share of orders per status, largest first.",
    rows: ranked(kpis.kpi_by_order_status, "orders"),
    title: (row) => words(row.order_status),
    column: "orders_pct",
    max: 100,
    describe: (row) => [
      [percent(row.orders_pct), "of all orders"],
      [whole(row.orders), "orders"],
    ],
  });
}

// ---------------------------------------------------------------- tables
const tablePlace = (name) => document.querySelector(`[data-table="${name}"]`);
const scrollBox = (label, table) =>
  html("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": label }, table);

/** A table that sorts by any column. `sortBy` sorts it from the start. */
function dataTable(name, label, rows, sortBy) {
  const columns = Object.keys(rows[0]).filter((column) => column in COLUMNS);
  const numeric = new Set(
    columns.filter((column) => rows.some((row) => typeof row[column] === "number")));
  const body = html("tbody");
  const heads = new Map();

  const cell = (row, column) => {
    const isKey = column === columns[0];
    const node = html(isKey ? "th" : "td", isKey ? { scope: "row" } : {},
      COLUMNS[column][1](row[column]));
    if (numeric.has(column)) node.className = "number";
    if (column === "seller_id") node.title = row[column];
    if (column === "description") node.className = "wrap";
    return node;
  };
  const fill = () => body.replaceChildren(...rows.map((row) =>
    html("tr", {}, ...columns.map((column) => cell(row, column)))));

  const sort = (column) => {
    const before = heads.get(column).getAttribute("aria-sort");
    const firstUp = numeric.has(column) ? before === "descending" : before !== "ascending";
    for (const head of heads.values()) head.removeAttribute("aria-sort");
    heads.get(column).setAttribute("aria-sort", firstUp ? "ascending" : "descending");
    // Text sorts as it is shown, months in the order of time.
    const key = numeric.has(column) || column === "calendar_month"
      ? (row) => row[column] : (row) => COLUMNS[column][1](row[column]);
    rows = [...rows].sort((rowA, rowB) => {
      const [a, b] = [key(rowA), key(rowB)];
      if (a === null || b === null) return (a === null) - (b === null); // always last
      const order = typeof a === "number" ? a - b : a.localeCompare(b, "en");
      return firstUp ? order : -order;
    });
    fill();
  };
  for (const column of columns) {
    const heading = COLUMNS[column][0].replace(/ (?!\()/g, "\u00a0"); // breaks only before "("
    const button = html("button", { type: "button" }, heading);
    button.addEventListener("click", () => sort(column));
    heads.set(column, html("th", { scope: "col", "data-column": column }, button));
    if (numeric.has(column)) heads.get(column).className = "number";
  }
  if (sortBy) sort(sortBy);
  else fill();
  tablePlace(name).append(scrollBox(label,
    html("table", {}, html("thead", {}, html("tr", {}, ...heads.values())), body)));
}

function tables() {
  dataTable("kpi_by_month", "KPIs by month", kpis.kpi_by_month);
  dataTable("kpi_delivery_stages_by_month", "Delivery stages by month",
    kpis.kpi_delivery_stages_by_month);
  dataTable("kpi_by_customer_state", "KPIs by customer state", kpis.kpi_by_customer_state);
  dataTable("kpi_by_category", "KPIs by category", kpis.kpi_by_category);
  dataTable("kpi_by_delivery_result", "KPIs by delivery result", kpis.kpi_by_delivery_result);
  dataTable("kpi_by_payment_type", "KPIs by payment type", kpis.kpi_by_payment_type);
  dataTable("kpi_by_order_status", "KPIs by order status", kpis.kpi_by_order_status);
  dataTable("kpi_by_seller", "KPIs by seller", kpis.kpi_by_seller, "orders");
  dataTable("kpi_by_route", "KPIs by route", kpis.kpi_by_route, "orders");
  if (data.warnings.length) {
    dataTable("warnings", "Warnings of the data checks", data.warnings, "violations");
  } else {
    tablePlace("warnings").append("No check gave a warning.");
  }
  tablePlace("kpi_overview").append(scrollBox("All totals", html("table", {}, html("tbody", {},
    ...Object.entries(overview).map(([column, value]) =>
      html("tr", { "data-column": column }, html("th", { scope: "row" }, COLUMNS[column][0]),
        html("td", { class: "number" }, COLUMNS[column][1](value))))))));
}

// ---------------------------------------------------------------- text
function totals() {
  const o = overview;
  const tiles = [
    ["on_time_pct", "On-time delivery", "",
      `${whole(o.delivered_orders - o.late_orders)} of ${whole(o.delivered_orders)} delivered `
      + "orders arrived by the estimated date"],
    ["orders", "Orders", "", `${whole(o.delivered_orders)} of them delivered`],
    ["avg_delivery_days", "Delivery time", " days", "average from purchase to delivery"],
    ["avg_days_late", "Delay", " days", `average of the ${whole(o.late_orders)} late orders`],
    ["freight_pct", "Freight", "",
      `of the item value: ${reais(o.freight_value)} of ${reais(o.item_value)}`],
    ["avg_review_score", "Review score", " of 5", `average of ${whole(o.reviews)} reviews`],
  ];
  document.getElementById("tiles").append(...tiles.map(([column, label, unit, note], index) =>
    html("div", index ? {} : { class: "hero" }, html("dt", {}, label),
      html("dd", { class: "value" }, html("b", { "data-column": column },
        COLUMNS[column][1](o[column])), unit), html("dd", {}, note))));
}

function captions() {
  const { total, passed, failed, warnings } = data.checks;
  const [date, time] = data.run_finished_at_utc.split("T");
  document.getElementById("period").append(`${whole(overview.orders)} generated orders from `
    + `${day(overview.first_order_date)} to ${day(overview.last_order_date)}`);
  document.getElementById("run").append(icon("good"),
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

  for (const node of document.querySelectorAll("[data-range]")) {
    const [view, column] = node.dataset.range.split(" ");
    const values = kpis[view].map((row) => row[column]);
    node.textContent = `${whole(Math.min(...values))} to ${whole(Math.max(...values))}`;
  }
  for (const node of document.querySelectorAll("[data-rows]")) {
    node.textContent = whole(kpis[node.dataset.rows].length);
  }
}

// ---------------------------------------------------------------- start
const main = document.querySelector("main");
main.hidden = false; // the charts measure the width they have
try {
  document.body.append(tooltip);
  captions();
  totals();
  onTimeChart();
  stageChart();
  barCharts();
  tables();
  document.getElementById("fallback").remove();
} catch (error) {
  main.hidden = true; // no half-drawn dashboard: the fallback text stays
  throw error;
}
