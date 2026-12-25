// Building blocks: elements, messages, the tooltip and reading a chart item by item.

const build = (node, attributes, children) => {
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...children); // text stays text and is never read as HTML
  return node;
};
const html = (tag, attributes = {}, ...children) =>
  build(document.createElement(tag), attributes, children);
const svg = (tag, attributes = {}, ...children) =>
  build(document.createElementNS("http://www.w3.org/2000/svg", tag), attributes, children);

const byId = (id) => document.getElementById(id);
const chartPlace = (name) => document.querySelector(`[data-chart="${name}"]`);
const tablePlace = (name) => document.querySelector(`[data-table="${name}"]`);
const toolPlace = (name) => document.querySelector(`[data-tools="${name}"]`);

const button = (text, onClick, attributes = {}) => {
  const node = html("button", { type: "button", ...attributes }, text);
  node.addEventListener("click", onClick);
  return node;
};
const nothing = (text, ...actions) => html("p", { class: "nothing" }, text, ...actions);

const icon = (kind) =>
  svg("svg", { class: "status", viewBox: "0 0 16 16", "aria-hidden": "true" },
    ...(kind === "good"
      ? [svg("circle", { class: "fill-good", cx: 8, cy: 8, r: 8 }),
        svg("path", { class: "tick", d: "M4.5 8.5l2.5 2.5l4.5 -5.5" })]
      : [svg("path", { class: "fill-warning", d: "M8 1l7.5 14h-15z" }),
        svg("path", { class: "bang", d: "M8 6v4.5M8 12.7v0" })]));

/** Radio buttons that look like one control. `options` are [value, text]. */
function choice(place, name, legend, options, onChange) {
  place.append(html("fieldset", { class: "choice" },
    html("legend", { class: "visually-hidden" }, legend),
    ...options.map(([value, text], index) => {
      const input = html("input", { type: "radio", name, value });
      input.checked = index === 0;
      input.addEventListener("change", () => onChange(value));
      return html("label", {}, input, html("span", {}, text));
    })));
}

let fading;
/** A short message at the bottom of the window. */
function say(text) {
  // A dialog covers the page, so it has its own place for messages.
  const [toast] = document.querySelectorAll("dialog[open] > .toast, body > .toast");
  toast.textContent = text;
  toast.classList.add("shown");
  clearTimeout(fading);
  fading = setTimeout(() => toast.classList.remove("shown"), 5000);
}

// ---------------------------------------------------------------- tooltip
const tooltip = html("div", { class: "tooltip", hidden: "" });

/** The part of the window that nothing covers: the dialog, or the page below its bars. */
function freeArea(box) {
  const dialog = box.closest("dialog");
  if (dialog) return dialog.getBoundingClientRect();
  const { clientWidth: right, clientHeight: bottom } = document.documentElement;
  const bars = [...document.querySelectorAll(".notice, .filter, .months")];
  const top = Math.max(...bars.map((bar) => bar.getBoundingClientRect().bottom));
  return { left: 0, right, top, bottom };
}

/**
 * Show the tooltip in `box`, so that it scrolls with its chart. `lines` are
 * [value, label, colour or nothing]; x and y are window positions.
 */
function showTooltip(box, title, lines, x, y, hint) {
  tooltip.replaceChildren(html("strong", {}, title), ...lines.map(([value, label, colour]) => {
    const line = html("div", {}, html("strong", {}, value), ` ${label}`);
    if (colour) line.prepend(html("span", { class: `key back-${colour}` }));
    return line;
  }));
  if (hint) tooltip.append(html("div", { class: "hint" }, hint));
  tooltip.hidden = false;
  box.append(tooltip);
  const { width, height } = tooltip.getBoundingClientRect();
  const area = freeArea(box);
  const left = x + 14 + width > area.right - 8 ? x - 14 - width : x + 14;
  const top = Math.min(y - height / 2, area.bottom - height - 8);
  const { left: boxLeft, top: boxTop } = box.getBoundingClientRect();
  tooltip.style.left = `${Math.max(area.left + 8, left) - boxLeft}px`;
  tooltip.style.top = `${Math.max(area.top + 8, top) - boxTop}px`;
}

/**
 * Point at, touch or focus `target` to read one of its items; the arrow keys move on.
 * A click, a second tap or Enter opens the item.
 *
 * `count()` is the number of items and `at(event)` the item at a pointer. `select(index,
 * x, y, hint)` marks an item: -1 means none, and there is no position when a key was used.
 * `down` is how far the item below is, in a table of items.
 */
function explore(target, { count, at, select, open, down = 1 }) {
  let current = -1, pointer = "mouse", tapped = -1, opened = 0;
  const go = (index, how, x, y) => {
    current = index;
    if (index < 0) tapped = -1;
    tooltip.hidden = true;
    select(index, x, y, `${how} for the details`);
  };
  const point = (event) => {
    pointer = event.pointerType;
    if (count()) go(at(event), pointer === "touch" ? "Tap again" : "Click", event.clientX, event.clientY);
  };
  const enter = () => {
    opened = current;
    go(-1);
    open(opened);
  };
  target.addEventListener("pointermove", point);
  target.addEventListener("pointerdown", point);
  target.addEventListener("click", () => {
    const wanted = pointer !== "touch" || tapped === current; // the first tap reads
    tapped = current;
    if (current >= 0 && wanted) enter();
  });
  target.addEventListener("pointercancel", () => go(-1));
  target.addEventListener("pointerleave", (event) => {
    if (event.pointerType !== "touch") go(-1); // a tap keeps its tooltip
  });
  target.addEventListener("blur", () => go(-1));
  target.addEventListener("focus", () => {
    // After the details closed, go on where they were opened.
    if (count() && target.matches(":focus-visible")) go(Math.min(opened, count() - 1), "Enter");
    opened = 0;
  });
  target.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && current >= 0) enter();
    // Escape only hides the tooltip; the next one closes a dialog.
    if (event.key === "Escape" && !tooltip.hidden) {
      event.preventDefault();
      go(-1);
    }
    const step = typeof down === "function" ? down() : down;
    const next = {
      ArrowRight: current + 1, ArrowDown: current + step, ArrowLeft: current - 1,
      ArrowUp: current - step, Home: 0, End: count() - 1,
    }[event.key];
    if (next === undefined || !count()) return;
    event.preventDefault();
    go(Math.max(0, Math.min(next, count() - 1)), "Enter");
  });
}
