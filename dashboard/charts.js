// Charts. Each one is drawn again when the reader chooses something else.

const charts = new Map();

/** Draw the chart at the place `name`, for the first time or with other `options`. */
function chart(make, name, options) {
  if (!charts.has(name)) charts.set(name, make(chartPlace(name)));
  charts.get(name)(options);
}

// ---------------------------------------------------------------- charts over months
const FRAME = { height: 250, top: 22, bottom: 40, left: 44 };

/** At most four round steps from 0 to at least `most`. Counts have no half steps. */
function scale(most, isCount) {
  const rough = Math.max(most / 4, isCount ? 1 : 0.1);
  const power = 10 ** Math.floor(Math.log10(rough));
  const factors = isCount ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10];
  const step = power * factors.find((factor) => factor * power >= rough);
  return { step, steps: Math.max(1, Math.ceil(most / step)) };
}

/**
 * A chart with one position per month. In its options, `plot(chart, x, y, band)` draws the
 * data, `most` is the value to make room for and `describe(row)` returns the tooltip lines.
 */
function monthChart(place) {
  const legend = html("ul", { class: "legend" });
  const box = html("div", { class: "plot", role: "group" });
  place.append(legend, box);
  let options, width, band, marker;
  const { height, top, bottom, left } = FRAME;
  const x = (index) => left + band * (index + 0.5);

  const draw = () => {
    const { rows, most, isCount, unit = "", right = 80, plot, empty } = options;
    width = box.clientWidth;
    if (!width) return; // in a closed dialog
    if (empty) {
      box.replaceChildren(nothing(empty));
      return;
    }
    const { step, steps } = scale(most, isCount);
    const y = (value) => height - bottom - ((height - top - bottom) * value) / (step * steps);
    band = (width - left - right) / rows.length;
    marker = svg("g");
    const drawing = svg("svg", { width, height, "aria-hidden": "true" }, marker);
    for (let index = 0; index <= steps; index += 1) {
      const value = Number((index * step).toFixed(2));
      const line = { x1: left, x2: width - right, y1: y(value), y2: y(value) };
      drawing.append(
        svg("line", { class: index ? "grid" : "axis", ...line }),
        svg("text", { x: left - 8, y: y(value) + 4, "text-anchor": "end" }, `${value}${unit}`),
      );
    }
    let shownYear;
    rows.forEach((row, index) => {
      const [name, year] = month(row.calendar_month).split(" ");
      if (band < 34 && !["Jan", "Apr", "Jul", "Oct"].includes(name)) return;
      const at = { x: x(index), "text-anchor": "middle" };
      drawing.append(svg("text", { ...at, y: height - bottom + 17 }, name));
      if (year !== shownYear) drawing.append(svg("text", { ...at, y: height - bottom + 33 }, year));
      shownYear = year;
    });
    plot(drawing, x, y, band);
    box.replaceChildren(drawing);
  };
  new ResizeObserver(() => {
    if (options && box.clientWidth !== width) draw();
  }).observe(box);

  explore(box, {
    count: () => (options.empty ? 0 : options.rows.length),
    at: ({ clientX }) => {
      const index = Math.floor((clientX - box.getBoundingClientRect().left - left) / band);
      return Math.max(0, Math.min(index, options.rows.length - 1));
    },
    select(index, clientX, clientY, hint) {
      marker?.replaceChildren();
      if (index < 0) return;
      marker.append(svg("rect", {
        class: "band", x: x(index) - band / 2, y: top, width: band, height: height - top - bottom,
      }));
      const { left: boxLeft, top: boxTop } = box.getBoundingClientRect();
      const row = options.rows[index];
      showTooltip(box, month(row.calendar_month), options.describe(row),
        clientX ?? boxLeft + x(index), clientY ?? boxTop + height / 2, hint);
    },
    open: (index) => options.open(options.rows[index]),
  });

  return (next) => {
    options = next;
    box.setAttribute("aria-label", options.label);
    box.tabIndex = options.empty ? -1 : 0;
    legend.replaceChildren(...(options.empty ? [] : options.legend ?? []).map(([colour, text]) =>
      html("li", {}, html("span", { class: `back-${colour}` }), text)));
    draw();
  };
}

/** Plot a line with its highest and lowest value, and `average` as a line across. */
const linePlot = (rows, column, average, show) => (drawing, x, y) => {
  const start = x(-0.5), end = x(rows.length - 0.5);
  drawing.append(
    svg("line", { class: "average", x1: start, x2: end, y1: y(average), y2: y(average) }),
    svg("text", { x: end + 8, y: y(average) - 2 }, "Average"),
    svg("text", { class: "strong", x: end + 8, y: y(average) + 13 }, show(average)),
  );
  // A month without deliveries has no value: the line stops and starts again.
  const parts = [[]];
  rows.forEach((row, index) => {
    if (row[column] === null) parts.push([]);
    else parts.at(-1).push([x(index), y(row[column])]);
  });
  for (const part of parts.filter(({ length }) => length)) {
    const line = `M${part.join("L")}`;
    drawing.append(
      svg("path", { class: "wash", d: `${line}L${part.at(-1)[0]},${y(0)}L${part[0][0]},${y(0)}Z` }),
      svg("path", { class: "line", d: `${line}h0` }),
    );
  }
  const values = rows.map((row) => row[column]);
  const known = values.filter((value) => value !== null);
  for (const [value, offset] of new Map([[Math.min(...known), 19], [Math.max(...known), -11]])) {
    const place = x(values.indexOf(value));
    drawing.append(
      svg("circle", { class: "dot", cx: place, cy: y(value), r: 5 }),
      svg("text", { class: "strong", x: place, y: y(value) + offset, "text-anchor": "middle" },
        show(value)),
    );
  }
};

/** Plot one column per month. `parts(row)` lists its parts upwards: [upper end, colour]. */
const columnPlot = (rows, parts) => (drawing, x, y, band) => {
  const width = Math.min(24, band * 0.7);
  rows.forEach((row, index) => {
    const visible = parts(row).filter(([end], part, all) => end > (all[part - 1]?.[0] ?? 0));
    let from = y(0);
    visible.forEach(([end, colour], part) => {
      const isTop = part === visible.length - 1;
      const height = Math.max(1, from - y(end) - (isTop ? 0 : 2)); // a gap between the parts
      const radius = isTop ? Math.min(4, height, width / 2) : 0;
      drawing.append(svg("path", {
        class: `fill-${colour}`,
        d: `M${x(index) - width / 2},${from}v${radius - height}q0,${-radius} ${radius},${-radius}`
          + `h${width - 2 * radius}q${radius},0 ${radius},${radius}v${height - radius}z`,
      }));
      from = y(end);
    });
  });
};

// ---------------------------------------------------------------- bars
/** Largest value first, rows without a value last. */
const ranked = (rows, column) =>
  [...rows].sort((a, b) => (b[column] ?? -Infinity) - (a[column] ?? -Infinity));

/** One bar per row of `column`. A bar of the value `max` (or the largest) fills the width. */
function barChart(place) {
  const list = html("ul", { class: "bars" });
  const box = html("div", { class: "plot", role: "group" }, list);
  place.append(box);
  let options, items = [];
  explore(box, {
    count: () => items.length,
    at: ({ clientY }) => {
      const index = items.findIndex((item) => clientY < item.getBoundingClientRect().bottom);
      return index < 0 ? items.length - 1 : index;
    },
    select(index, clientX, clientY, hint) {
      items.forEach((item, position) => item.classList.toggle("active", position === index));
      if (index < 0) return;
      const { left, top, width, height } = items[index].getBoundingClientRect();
      const row = options.rows[index];
      showTooltip(box, options.title(row), options.describe(row),
        clientX ?? left + width / 2, clientY ?? top + height / 2, hint);
    },
    open: (index) => options.open(options.rows[index]),
  });

  return (next) => {
    options = next;
    const { label, rows, column, colour = () => 1 } = options;
    const show = options.show ?? COLUMNS[column][1];
    const longest = (options.max ?? Math.max(...rows.map((row) => row[column]))) || 1;
    const values = rows.map((row) => show(row[column]));
    const room = Math.max(0, ...values.map(({ length }) => length)) + 2;
    items = rows.map((row, index) => {
      const bar = html("span", { class: `bar back-${colour(row)}` });
      bar.style.width = `calc((100% - ${room}ch) * ${row[column] / longest})`;
      return html("li", {}, html("span", { class: "name" }, options.title(row)),
        html("span", { class: "track" }, bar, html("span", { class: "value" }, values[index])));
    });
    box.setAttribute("aria-label", label);
    box.tabIndex = items.length ? 0 : -1;
    list.replaceChildren(...items);
  };
}

// ---------------------------------------------------------------- counts by row and month
/** A table of counts: `rows` are [title, counts]. The largest count of a row is darkest. */
function heatTable(place) {
  const table = html("table", { class: "heat" });
  const scroller = html("div", { class: "scroll", role: "region" }, table);
  const box = html("div", { class: "plot" }, scroller);
  place.append(box);
  let options, cells = [];
  const find = (index) =>
    [Math.floor(index / options.months.length), index % options.months.length];
  explore(scroller, {
    count: () => cells.length,
    at: ({ target }) => cells.indexOf(target.closest("td")),
    down: () => options.months.length,
    select(index, clientX, clientY, hint) {
      cells.forEach((cell, position) => cell.classList.toggle("active", position === index));
      if (index < 0) return;
      if (clientX === undefined) cells[index].scrollIntoView({ block: "nearest", inline: "nearest" });
      const { left, bottom } = cells[index].getBoundingClientRect();
      const [row, column] = find(index);
      const [title, counts] = options.rows[row];
      showTooltip(box, `${title}, ${month(options.months[column])}`,
        [[whole(counts[column] ?? 0), "orders"]], clientX ?? left, clientY ?? bottom, hint);
    },
    open: (index) => options.open(...find(index)),
  });

  return (next) => {
    options = next;
    scroller.tabIndex = 0;
    scroller.setAttribute("aria-label", options.label);
    const heads = options.months.map((value) => {
      const [name, year] = month(value).split(" ");
      return html("th", { scope: "col" }, name, html("small", {}, year));
    });
    cells = [];
    const body = options.rows.map(([title, counts]) => {
      const most = Math.max(...counts.map((value) => value ?? 0));
      return html("tr", {}, html("th", { scope: "row" }, title), ...counts.map((value) => {
        const cell = html("td", {}, value ? whole(value) : "");
        if (value) cell.style.setProperty("--heat", `${8 + (40 * value) / most}%`);
        cells.push(cell);
        return cell;
      }));
    });
    table.replaceChildren(html("thead", {}, html("tr", {}, html("td"), ...heads)),
      html("tbody", {}, ...body));
  };
}
