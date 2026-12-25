// Tables: sort by any heading, search, and download the listed rows as CSV.

const amount = (number, [one, many]) => `${whole(number)} ${number === 1 ? one : many}`;

// "sao" finds "São Paulo".
const searchable = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

const scrollBox = (label, table) =>
  html("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": label }, table);

/**
 * Put a table at `place` and return the function that fills it with rows. In the options,
 * `sortBy` is the column that sorts it at first, `hidden` lists columns that only the CSV
 * file has, `open(row)` makes the first column a button, and `file()` names the CSV file.
 */
function dataTable(place, { label, noun, sortBy, hidden = [], open, file, searches = false }) {
  const head = html("tr"), body = html("tbody");
  const table = scrollBox(label, html("table", {}, html("thead", {}, head), body));
  const count = html("p", { class: "count", role: "status" });
  const search = html("input", { type: "search", placeholder: "Search", "aria-label": `Search ${noun[1]}` });
  const save = button("Download CSV", () => download(`${file()}.csv`, csv(listed)));
  const none = nothing("");
  place.append(html("div", { class: "table-tools" }, count, ...(searches ? [search] : []), save),
    table, none);

  let rows = [], listed = [], columns = [], numeric = new Set();
  let sorted = sortBy, up = false;

  const cell = (row, column) => {
    const isKey = column === columns[0];
    const text = format(column, row[column]);
    const node = html(isKey ? "th" : "td", isKey ? { scope: "row" } : {},
      isKey && open ? button(text, () => open(row), { class: "link" }) : text);
    if (numeric.has(column)) node.className = "number";
    if (column === "description") node.className = "wrap";
    if (column === "delivery_result" && row.is_late === 1) node.className = "late";
    if (COLUMNS[column][1] === shortId) node.title = row[column];
    return node;
  };

  const fill = () => {
    const wanted = searchable(search.value.trim());
    listed = rows.filter((row) => columns.some((column) => !numeric.has(column)
      && (searchable(format(column, row[column])).includes(wanted)
        || searchable(String(row[column])).includes(wanted))));
    if (sorted) {
      // Text sorts as it is shown, dates in the order of time.
      const raw = numeric.has(sorted) || [month, day].includes(COLUMNS[sorted][1]);
      const key = (row) => (raw ? row[sorted] : format(sorted, row[sorted]));
      listed.sort((rowA, rowB) => {
        const [a, b] = [key(rowA), key(rowB)];
        if (a === null || b === null) return (a === null) - (b === null); // always last
        const order = typeof a === "number" ? a - b : a.localeCompare(b, "en");
        return up ? order : -order;
      });
    }
    body.replaceChildren(...listed.map((row) =>
      html("tr", {}, ...columns.map((column) => cell(row, column)))));
    count.textContent = listed.length === rows.length
      ? amount(rows.length, noun) : `${whole(listed.length)} of ${amount(rows.length, noun)}`;
    save.disabled = !listed.length;
    table.hidden = !listed.length;
    none.hidden = Boolean(listed.length);
    none.textContent = rows.length
      ? `No ${noun[1]} match this search.` : `No ${noun[1]} match this choice.`;
  };
  search.addEventListener("input", fill);

  const drawHead = () => head.replaceChildren(...columns.map((column) => {
    const text = heading(column).replace(/ (?!\()/g, "\u00a0"); // breaks only before "("
    const node = html("th", { scope: "col", "data-column": column }, button(text, () => {
      up = sorted === column ? !up : !numeric.has(column);
      sorted = column;
      drawHead();
      head.querySelector(`[data-column="${column}"] button`).focus();
      fill();
    }));
    if (numeric.has(column)) node.className = "number";
    if (column === sorted) node.setAttribute("aria-sort", up ? "ascending" : "descending");
    return node;
  }));

  return (next) => {
    rows = next;
    if (rows.length) {
      columns = Object.keys(rows[0]).filter((name) => name in COLUMNS && !hidden.includes(name));
      numeric = new Set(columns.filter((column) =>
        rows.every((row) => typeof row[column] !== "string")));
      drawHead();
    }
    fill();
  };
}

// ---------------------------------------------------------------- CSV
/** Every column of the view under its name in the database, with the digits it has there. */
function csv(rows) {
  const columns = Object.keys(rows[0]);
  const cell = (column, value) => {
    if (value === null) return "";
    if (typeof value === "number") return value.toFixed(COLUMNS[column]?.[1].places ?? 0);
    // A spreadsheet would run text such as "=1+1" as a formula.
    const text = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  return [columns, ...rows.map((row) => columns.map((column) => cell(column, row[column])))]
    .map((line) => `${line.join(",")}\r\n`).join("");
}

function download(name, text) {
  const link = html("a", {
    href: URL.createObjectURL(new Blob([text], { type: "text/csv" })), download: name,
  });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
  say(`Saved as ${name}`);
}

/** Such as "synthetic-orders-2017-01-to-2017-03". */
const fileName = (what) => `synthetic-${what}-${view.first}-to-${view.last}`;
