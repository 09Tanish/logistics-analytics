// The data inside the page, and the part of it that the reader chose.

let data; // the content of kpis.json
let months; // every month with orders
let view; // the chosen months, and the details if they are open: { first, last, show, filters }

function load() {
  data = JSON.parse(byId("data").textContent);
  months = data.kpis.kpi_by_month.map((row) => row.calendar_month).sort();
  if (!months.length) throw new Error("It holds no orders.");
}

const inPeriod = ({ first, last }, value) => first <= value && value <= last;
const named = ({ columns }, rows) =>
  rows.map((row) => Object.fromEntries(columns.map((column, index) => [column, row[index]])));

/** The rows of a KPI view for the chosen months. The database calculated them for every period. */
function kpiRows(name, period = view) {
  const table = data.ranges[name];
  return table
    ? named(table, table.rows[`${period.first}/${period.last}`])
    : data.kpis[name].filter((row) => inPeriod(period, row.calendar_month));
}

/** The orders, items or payments that `view` lists. */
function detailRows({ show, filters }) {
  const table = data.details[`detail_${show}`];
  return named(table, table.rows).filter((row) => inPeriod(view, row.calendar_month)
    && Object.entries(filters).every(([column, value]) => String(row[column]) === value));
}

// ---------------------------------------------------------------- the address
// The view is in the address, after "#": Back works, and a link or a reload keeps it.

const wholePeriod = () => ({ first: months[0], last: months.at(-1), show: null, filters: {} });

function address() {
  const { first, last, show, filters } = view;
  const all = wholePeriod();
  const parts = new URLSearchParams();
  if (first !== all.first || last !== all.last) {
    parts.set("from", first);
    parts.set("to", last);
  }
  if (show) parts.set("show", show);
  for (const [column, value] of Object.entries(filters)) parts.set(column, value);
  return `#${parts}`;
}

/** The view that the address asks for, or the whole period if it does not fit the data. */
function askedView() {
  const all = wholePeriod();
  const { from: first = all.first, to: last = all.last, show = null, ...filters } =
    Object.fromEntries(new URLSearchParams(location.hash.slice(1)));
  const columns = show === null ? [] : data.details[`detail_${show}`]?.columns;
  const fits = months.includes(first) && months.includes(last) && first <= last
    && columns && Object.keys(filters).every((column) => columns.includes(column));
  if (fits) return { first, last, show, filters };
  say("The address does not fit this data. All months are shown.");
  return all;
}

/** Change the view. `how` is "pushState" for a step that Back undoes, or "replaceState". */
function change(changes, how = "pushState") {
  const opened = Boolean(changes.show) && how === "pushState";
  view = { ...view, ...changes };
  try {
    history[how](how === "pushState" ? { opened } : history.state, "", address());
  } catch {
    // Some previews forbid this. Then only Back and links do not work.
  }
  draw();
}
