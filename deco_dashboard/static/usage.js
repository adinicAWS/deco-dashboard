// Usage history section of the full page (ES module). Uses formatBytes and formatRate from
// /format.js and the chart numbers from /chart-model.js, both loaded as classic scripts first.
const SVG_NS = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);
const RANGES = ["24h", "7d", "30d"];
const VIEWS = ["data", "speed"];
const REFRESH_MS = 60_000; // usage changes slowly: no need to ask every few seconds
const HEIGHT = 240;
const MARGIN = { left: 44, right: 8, top: 10, bottom: 22 }; // left grows to fit the axis labels

const state = { range: "24h", view: "data", mac: "", series: null, devices: null, selected: -1, message: "" };
let loadToken = 0;

const chartBox = $("usage-chart");
const readout = $("usage-readout");
const message = $("usage-message");
const deviceSelect = $("usage-device");
const DEFAULT_READOUT = "Hover over or tap a bar for details.";

function svg(name, attrs = {}) {
  const el = document.createElementNS(SVG_NS, name);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return el;
}

function valueFormatter() {
  return state.view === "data" ? formatBytes : formatRate;
}

function drawChart() {
  const points = state.series?.points ?? [];
  const model = chartModel(points, state.view);
  const fmt = valueFormatter();
  const left = Math.max(MARGIN.left, ...model.ticks.map((t) => axisLabelWidth(fmt(t)))); // labels are never cut off
  const width = Math.max(280, chartBox.clientWidth || 600);
  const plotW = width - left - MARGIN.right;
  const plotH = HEIGHT - MARGIN.top - MARGIN.bottom;
  const n = Math.max(points.length, 1);
  const slot = plotW / n;
  const gap = slot > 6 ? 2 : slot > 2.5 ? 1 : 0;
  const barW = Math.max(slot - gap, 0.5);
  const y = (v) => MARGIN.top + plotH - (v / model.yMax) * plotH;

  const root = svg("svg", { viewBox: `0 0 ${width} ${HEIGHT}`, role: "img", "aria-label": "Usage per hour" });
  for (const t of model.ticks) {
    root.append(svg("line", { class: "grid-line", x1: left, x2: width - MARGIN.right, y1: y(t), y2: y(t) }));
    const label = svg("text", { class: "axis-text", x: left - 6, y: y(t) + 4, "text-anchor": "end" });
    label.textContent = fmt(t);
    root.append(label);
  }
  for (const b of model.bars) {
    const x = left + b.index * slot + gap / 2;
    if (!b.empty) {
      const hd = (b.down / model.yMax) * plotH;
      const hu = (b.up / model.yMax) * plotH;
      root.append(svg("rect", { class: "bar-down", x, y: y(b.down), width: barW, height: hd }));
      root.append(svg("rect", { class: "bar-up", x, y: y(b.down + b.up), width: barW, height: hu }));
      if (b.peak !== null) {
        root.append(svg("line", { class: "peak-mark", x1: x, x2: x + barW, y1: y(b.peak), y2: y(b.peak) }));
      }
    }
    const hit = svg("rect", {
      class: b.index === state.selected ? "hit selected" : "hit",
      x: left + b.index * slot, y: MARGIN.top, width: slot, height: plotH, "data-i": b.index,
    });
    hit.dataset.i = String(b.index);
    root.append(hit);
  }
  for (const l of xLabels(points, state.range)) {
    const label = svg("text", { class: "axis-text", x: left + l.index * slot + slot / 2, y: HEIGHT - 6, "text-anchor": "middle" });
    label.textContent = l.text;
    root.append(label);
  }
  chartBox.replaceChildren(root);
  $("usage-peak-key").hidden = $("usage-peak-text").hidden = state.view !== "speed";
}

function showReadout(i) {
  const p = state.series?.points?.[i];
  if (!p) return;
  state.selected = i;
  readout.textContent = describeHour(p, formatBytes, formatRate);
  for (const el of chartBox.querySelectorAll?.(".hit") ?? []) el.classList.toggle("selected", el.dataset.i === String(i));
}

function drawTable() {
  const rows = $("usage-rows");
  const items = state.devices?.devices ?? [];
  rows.replaceChildren(...items.map((d) => {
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
  for (const r of RANGES) $(`usage-r-${r}`).setAttribute("aria-pressed", String(r === state.range));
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
  const seriesUrl = `/api/usage/series?range=${state.range}${state.mac ? `&mac=${encodeURIComponent(state.mac)}` : ""}`;
  try {
    const [series, devices] = await Promise.all([getJson(seriesUrl), getJson(`/api/usage/devices?range=${state.range}`)]);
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
  drawButtons();
  load();
}

for (const r of RANGES) $(`usage-r-${r}`).addEventListener("click", () => choose({ range: r }));
for (const v of VIEWS) $(`usage-v-${v}`).addEventListener("click", () => { state.view = v; state.selected = -1; draw(); });
deviceSelect.addEventListener("change", () => choose({ mac: deviceSelect.value }));
$("usage-rows").addEventListener("click", (e) => {
  const tr = e.target.closest("tr");
  if (tr?.dataset.mac) choose({ mac: tr.dataset.mac });
});
chartBox.addEventListener("click", (e) => {
  if (e.target.dataset?.i !== undefined) showReadout(Number(e.target.dataset.i));
});
chartBox.addEventListener("pointermove", (e) => {
  if (e.pointerType === "mouse" && e.target.dataset?.i !== undefined) showReadout(Number(e.target.dataset.i));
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
