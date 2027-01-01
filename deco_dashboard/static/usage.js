// Usage section of the full page (ES module): the last 24 hours, minute by minute.
// Uses formatBytes and formatRate from /format.js and the chart maths from /chart-model.js,
// both loaded as classic scripts first.
const SVG_NS = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);
const VIEWS = ["data", "speed"];
const REFRESH_MS = 60_000; // the data changes once a minute: no need to ask every few seconds
const HEIGHT = 240;
const MARGIN = { left: 44, right: 8, top: 10, bottom: 22 }; // left grows to fit the axis labels

const state = { view: "data", mac: "", series: null, devices: null, selected: -1 };
let loadToken = 0;
let geometry = null; // where the last chart was drawn, for finding the point under the pointer

const chartBox = $("usage-chart");
const readout = $("usage-readout");
const message = $("usage-message");
const deviceSelect = $("usage-device");
const DEFAULT_READOUT = "Hover over or tap the chart for details.";

function svg(name, attrs = {}) {
  const el = document.createElementNS(SVG_NS, name);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return el;
}

function drawChart() {
  const points = state.series?.points ?? [];
  const model = chartModel(points, state.view);
  const fmt = state.view === "data" ? formatBytes : formatRate;
  const left = Math.max(MARGIN.left, ...model.ticks.map((t) => axisLabelWidth(fmt(t)))); // labels are never cut off
  const width = Math.max(280, chartBox.clientWidth || 600);
  const plotW = width - left - MARGIN.right;
  const plotH = HEIGHT - MARGIN.top - MARGIN.bottom;
  const paths = chartPaths(model, { left, top: MARGIN.top, width: plotW, height: plotH });
  const y = (v) => MARGIN.top + plotH - (v / model.yMax) * plotH;

  const root = svg("svg", { viewBox: `0 0 ${width} ${HEIGHT}`, role: "img", "aria-label": "Usage in the last 24 hours, minute by minute" });
  for (const t of model.ticks) {
    root.append(svg("line", { class: "grid-line", x1: left, x2: width - MARGIN.right, y1: y(t), y2: y(t) }));
    const label = svg("text", { class: "axis-text", x: left - 6, y: y(t) + 4, "text-anchor": "end" });
    label.textContent = fmt(t);
    root.append(label);
  }
  root.append(svg("path", { class: "area-down", d: paths.down }));
  root.append(svg("path", { class: "area-up", d: paths.up }));
  if (state.view === "speed") root.append(svg("path", { class: "peak-line", d: paths.peak }));
  for (const l of xLabels(points)) {
    const label = svg("text", { class: "axis-text", x: left + l.index * paths.slot + paths.slot / 2, y: HEIGHT - 6, "text-anchor": "middle" });
    label.textContent = l.text;
    root.append(label);
  }
  const marker = svg("line", { class: "sel-line", x1: 0, x2: 0, y1: MARGIN.top, y2: MARGIN.top + plotH, visibility: "hidden" });
  root.append(marker);
  root.append(svg("rect", { class: "overlay", x: left, y: MARGIN.top, width: plotW, height: plotH })); // catches the pointer
  chartBox.replaceChildren(root);
  geometry = { root, width, left, slot: paths.slot, count: points.length, marker };
  $("usage-peak-key").hidden = $("usage-peak-text").hidden = state.view !== "speed";
}

function showPoint(i) {
  const p = state.series?.points?.[i];
  if (!p || !geometry) return;
  state.selected = i;
  readout.textContent = describeMinute(p, formatBytes, formatRate);
  const x = geometry.left + (i + 0.5) * geometry.slot;
  geometry.marker.setAttribute("x1", String(x));
  geometry.marker.setAttribute("x2", String(x));
  geometry.marker.setAttribute("visibility", "visible");
}

// The point under a pointer event: its position on the chart, scaled from screen to chart pixels.
function pointUnder(e) {
  if (!geometry) return -1;
  const box = geometry.root.getBoundingClientRect();
  if (!box.width) return -1;
  return pointerIndex(((e.clientX - box.left) * geometry.width) / box.width, geometry.left, geometry.slot, geometry.count);
}

function drawTable() {
  const items = state.devices?.devices ?? [];
  $("usage-rows").replaceChildren(...items.map((d) => {
    const tr = document.createElement("tr");
    tr.dataset.mac = d.mac;
    if (d.mac === state.mac) tr.classList.add("selected");
    for (const [text, cls] of [[d.name, ""], [formatBytes(d.down_bytes), "num"], [formatBytes(d.up_bytes), "num"], [formatBytes(d.down_bytes + d.up_bytes), "num"]]) {
      const td = document.createElement("td");
      td.textContent = text; // textContent: device names are not trusted
      if (cls) td.className = cls;
      tr.append(td);
    }
    return tr;
  }));
}

// Alphabetical, ignoring case, with runs of digits compared as numbers ("Cam 2" before "Cam 10").
// Devices with the same name are ordered by MAC, so the order never changes between refreshes.
// Written out here, and not via localeCompare's numeric option, so it behaves the same everywhere.
const chunks = (name) => name.toLocaleLowerCase().match(/\d+|\D+/g) ?? [];
function byName(a, b) {
  const x = chunks(a.name);
  const y = chunks(b.name);
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    if (x[i] === undefined) return -1;
    if (y[i] === undefined) return 1;
    const numeric = /^\d/.test(x[i]) && /^\d/.test(y[i]);
    const diff = numeric ? Number(x[i]) - Number(y[i]) : x[i].localeCompare(y[i]);
    if (diff) return diff;
  }
  return a.mac < b.mac ? -1 : a.mac > b.mac ? 1 : 0;
}

function drawDeviceChoice() {
  const items = state.devices?.devices ?? [];
  const options = [["", "Whole network"], ...[...items].sort(byName).map((d) => [d.mac, d.name])];
  if (state.mac && !items.some((d) => d.mac === state.mac)) options.push([state.mac, state.mac]);
  deviceSelect.replaceChildren(...options.map(([value, text]) => {
    const o = document.createElement("option");
    o.value = value;
    o.textContent = text;
    return o;
  }));
  deviceSelect.value = state.mac;
}

function drawButtons() {
  for (const v of VIEWS) $(`usage-v-${v}`).setAttribute("aria-pressed", String(v === state.view));
}

function setMessage(text) {
  message.textContent = text;
  message.hidden = !text;
}

function draw() {
  drawButtons();
  drawChart();
  drawTable();
  drawDeviceChoice();
  if (state.selected < 0) readout.textContent = DEFAULT_READOUT;
}

async function getJson(url) {
  const resp = await fetch(url, { cache: "no-store" });
  return { status: resp.status, body: await resp.json() };
}

async function load() {
  const token = ++loadToken; // a newer request (a click) makes older answers stale
  const seriesUrl = `/api/usage/series${state.mac ? `?mac=${encodeURIComponent(state.mac)}` : ""}`;
  try {
    const [series, devices] = await Promise.all([getJson(seriesUrl), getJson("/api/usage/devices")]);
    if (token !== loadToken) return;
    if (series.status === 404) {
      state.series = state.devices = null;
      setMessage("Usage history is turned off.");
    } else if (series.status !== 200 || devices.status !== 200) {
      setMessage("Could not load usage history.");
    } else {
      state.series = series.body;
      state.devices = devices.body;
      const none = !series.body.points.some((p) => p.seconds);
      setMessage(
        !series.body.history_available ? "Usage history could not be saved right now. Showing what was collected since the app started."
        : none ? "No usage recorded yet. The chart fills in as time passes." : ""
      );
    }
  } catch (e) {
    if (token !== loadToken) return;
    setMessage("Could not load usage history. Showing the last data.");
  }
  state.selected = -1;
  draw();
}

function choose(change) {
  Object.assign(state, change, { selected: -1 });
  load();
}

for (const v of VIEWS) $(`usage-v-${v}`).addEventListener("click", () => { state.view = v; state.selected = -1; draw(); });
deviceSelect.addEventListener("change", () => choose({ mac: deviceSelect.value }));
$("usage-rows").addEventListener("click", (e) => {
  const tr = e.target.closest("tr");
  if (tr?.dataset.mac) choose({ mac: tr.dataset.mac });
});
chartBox.addEventListener("click", (e) => {
  const i = pointUnder(e);
  if (i >= 0) showPoint(i);
});
chartBox.addEventListener("pointermove", (e) => {
  if (e.pointerType !== "mouse") return;
  const i = pointUnder(e);
  if (i >= 0) showPoint(i);
});
let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => state.series && drawChart(), 150);
});

const tick = async () => {
  try { await load(); } finally { setTimeout(tick, REFRESH_MS); }
};
tick();
