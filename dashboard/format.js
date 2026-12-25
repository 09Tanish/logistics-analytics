// How numbers, dates and names appear. The views round once, and a number keeps the
// digits that it has there. docs/KPIS.md defines every column.
"use strict";

const decimal = (places, before = "", after = "") => {
  const options = { minimumFractionDigits: places, maximumFractionDigits: places };
  const { format } = new Intl.NumberFormat("en-US", options);
  const show = (value) => (value === null ? "–" : `${before}${format(value)}${after}`);
  return Object.assign(show, { places }); // CSV files get the same digits
};
const whole = decimal(0);
const hundredth = decimal(2);
const percent = decimal(1, "", "%");
const days = decimal(2, "", " days");
const reais = decimal(0, "R$\u00a0"); // stays on one line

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

// Heading and format of every column that the page shows.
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
  order_id: ["Order", shortId],
  purchase_date: ["Purchased", day],
  delivery_days: ["Delivery time (days)", hundredth],
  delivery_vs_estimate_days: ["Days after the estimate", whole],
  payment_installments: ["Installments", whole],
  description: ["Check", plain],
  violations: ["Records", whole],
};
const heading = (column) => COLUMNS[column][0];
const format = (column, value) => COLUMNS[column][1](value);
