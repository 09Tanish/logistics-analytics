// The details of a KPI: the orders, items or payments behind it, in a dialog.

// The rows behind each KPI view, and the columns that name a row of it.
const BEHIND = {
  kpi_overview: ["orders", []],
  kpi_by_month: ["orders", ["calendar_month"]],
  kpi_by_customer_state: ["orders", ["customer_state"]],
  kpi_by_delivery_result: ["orders", ["delivery_result"]],
  kpi_by_order_status: ["orders", ["order_status"]],
  kpi_by_route: ["items", ["seller_state", "customer_state"]],
  kpi_by_seller: ["items", ["seller_id"]],
  kpi_by_category: ["items", ["category"]],
  kpi_by_payment_type: ["payments", ["payment_type"]],
};
const NOUNS = {
  orders: ["order", "orders"], items: ["item", "items"], payments: ["payment", "payments"],
};
// The order of the words in a title.
const PHRASES = {
  seller_id: (value) => `from seller ${shortId(value)}`,
  seller_state: (value) => `from ${state(value)}`,
  category: (value) => `in the category “${words(value)}”`,
  payment_type: (value) => `by ${words(value).toLowerCase()}`,
  customer_state: (value) => `to ${state(value)}`,
  order_status: (value) => `with the status “${words(value)}”`,
  delivery_result: (value) => `with the result “${words(value)}”`,
  calendar_month: (value) => `placed in ${month(value)}`,
};
// The filters above the table. "Delivery" also offers two flags.
const FILTERS = {
  orders: ["calendar_month", "customer_state", "order_status", "delivery_result"],
  items: ["calendar_month", "seller_id", "seller_state", "category", "customer_state", "delivery_result"],
  payments: ["calendar_month", "payment_type", "customer_state", "order_status", "delivery_result"],
};
const FLAGS = { is_delivered: "Delivered", is_late: "Late" };
const HIDDEN = ["calendar_month", "reviews"];

const behind = (name) => (row) => {
  const [show, keys] = BEHIND[name];
  change({ show, filters: Object.fromEntries(keys.map((key) => [key, row[key]])) });
};

function detailsTitle(show, { is_late: late, is_delivered: delivered, ...filters }) {
  const kind = late === "1" ? "late " : delivered === "1" ? "delivered " : "";
  const noun = show === "orders" ? `${kind}orders` : `${show}${kind && ` of ${kind}orders`}`;
  const phrases = Object.keys(PHRASES).filter((column) => column in filters);
  return [words(noun), ...phrases.map((column) => PHRASES[column](filters[column]))].join(" ");
}

/** The KPIs of what is listed, if a KPI view has them. The delivery flags do not matter. */
function drawFacts(show, { is_late, is_delivered, ...filters }) {
  const wanted = Object.keys(filters).sort().join();
  const name = Object.keys(BEHIND).find((view) =>
    BEHIND[view][0] === show && [...BEHIND[view][1]].sort().join() === wanted);
  const row = name && kpiRows(name).find((candidate) =>
    BEHIND[name][1].every((key) => candidate[key] === filters[key]));
  byId("facts-part").hidden = !row;
  if (!row) return;
  byId("facts-title").textContent = wanted
    ? `KPIs: ${detailsTitle(show, filters)}` : `KPIs: all ${show}`;
  const columns = Object.keys(row).filter((column) =>
    column in COLUMNS && !BEHIND[name][1].includes(column));
  byId("facts").replaceChildren(...columns.map((column) =>
    html("div", {}, html("dt", {}, heading(column)),
      html("dd", { "data-column": column }, format(column, row[column])))));
}

function drawFilters(show, filters) {
  const everything = detailRows({ show, filters: {} });
  byId("refine").replaceChildren(...FILTERS[show].map((column) => {
    const select = html("select", { "data-column": column }, html("option", { value: "" }, "All"));
    const values = new Set(everything.map((row) => row[column]));
    if (filters[column]) values.add(filters[column]);
    const texts = [...values].map((value) => [column, value, format(column, value)]);
    if (column !== "calendar_month") texts.sort((a, b) => a[2].localeCompare(b[2], "en"));
    else texts.sort((a, b) => a[1].localeCompare(b[1]));
    if (column === "delivery_result") {
      texts.unshift(...Object.entries(FLAGS).map(([flag, text]) => [flag, "1", text]));
    }
    for (const [owner, value, text] of texts) {
      const option = html("option", { value: `${owner}=${value}` }, text);
      option.selected = filters[owner] === value;
      select.append(option);
    }
    select.addEventListener("change", () => {
      const next = { ...view.filters };
      delete next[column];
      if (column === "delivery_result") for (const flag of Object.keys(FLAGS)) delete next[flag];
      if (select.value) {
        const [owner, ...value] = select.value.split("=");
        next[owner] = value.join("=");
      }
      change({ filters: next }, "replaceState");
      byId("refine").querySelector(`[data-column="${column}"]`).focus();
    });
    return html("label", {}, heading(column), select);
  }));
}

let fillDetails, shownDetails; // the table, and for which kind of rows it was made

function drawDetails() {
  const { show, filters, first, last } = view;
  const dialog = byId("details");
  if (!show) {
    shownDetails = undefined;
    if (dialog.open) dialog.close();
    return;
  }
  if (!dialog.open) {
    tooltip.hidden = true;
    dialog.showModal();
    byId("details-title").focus();
  }
  const rows = detailRows(view);
  byId("details-title").textContent = detailsTitle(show, filters);
  byId("details-period").textContent = `Orders placed in ${periodText(first, last)}. Synthetic data.`;
  drawFacts(show, filters);

  const shown = months.filter((value) => inPeriod(view, value));
  const listed = shown.map((value) => rows.filter((row) => row.calendar_month === value));
  const counts = shown.map((value, index) => ({
    calendar_month: value,
    rows: listed[index].length,
    late: listed[index].filter((row) => row.is_late === 1).length,
  }));
  byId("details-months").textContent = `Listed ${show} by month`;
  chart(monthChart, "details", {
    label: `Columns: listed ${show} per month, and how many are of late orders.`,
    rows: counts,
    empty: rows.length ? "" : `No ${show} match this choice.`,
    most: Math.max(...counts.map((row) => row.rows)),
    isCount: true,
    right: 12,
    legend: [[1, NOUNS[show][1]], [2, show === "orders" ? "late" : "of late orders"]],
    plot: columnPlot(counts, (row) => [[row.late, 2], [row.rows, 1]]),
    describe: (row) => [[whole(row.rows), show, 1],
      [whole(row.late), show === "orders" ? "late" : "of late orders", 2]],
    open: (row) => change(
      { filters: { ...view.filters, calendar_month: row.calendar_month } }, "replaceState"),
  });

  drawFilters(show, filters);
  if (shownDetails !== show) {
    shownDetails = show;
    tablePlace("details").replaceChildren();
    fillDetails = dataTable(tablePlace("details"), {
      label: `List of ${show}`,
      noun: NOUNS[show],
      sortBy: filters.is_late && show === "orders" ? "delivery_vs_estimate_days" : "purchase_date",
      hidden: HIDDEN,
      searches: true,
      file: () => fileName(show),
    });
  }
  fillDetails(rows);
}

function startDetails() {
  const dialog = byId("details");
  byId("close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close(); // beside the sheet
  });
  dialog.addEventListener("close", () => {
    if (!view.show) return;
    if (history.state?.opened) history.back(); // the same as closing it with Back
    else change({ show: null, filters: {} }, "replaceState");
  });
}
