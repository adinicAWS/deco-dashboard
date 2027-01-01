// Full page script, for current browsers (ES module, fetch, optional chaining).
// formatRate and formatConnection come from /format.js, loaded as a classic script first.
const DEFAULT_INTERVAL_S = 5;
const $ = (id) => document.getElementById(id);
const rows = $("rows");
const errorBox = $("error");
const updated = $("updated");
const totals = $("totals");
const demo = $("demo");

// Colour theme: the button cycles Auto, Light, Dark. theme.js applies the saved choice early.
const themeButton = $("theme");
let theme = decoTheme.read();
const showTheme = () => { themeButton.textContent = `Theme: ${theme[0].toUpperCase()}${theme.slice(1)}`; };
themeButton.addEventListener("click", () => {
  theme = decoTheme.next(theme);
  decoTheme.apply(theme);
  decoTheme.save(theme);
  showTheme();
});
showTheme();

const MESSAGES = {
  unreachable: "Cannot reach the Deco.",
  auth_failed: "The Deco rejected the login. Check the credentials and restart the dashboard.",
  bad_response: "The Deco sent a response the dashboard could not read.",
  starting: "Starting up. Waiting for the first reading from the Deco.",
};
const DASH = "\u2013";

// Must match the max-width in style.css where the table turns into cards.
const NARROW = "(max-width: 700px)";
const openMacs = new Set(); // cards the user opened; kept across refreshes, which rebuild the rows

function cell(tr, text, cls = "", title = "", label = "") {
  const td = document.createElement("td");
  td.textContent = text; // textContent: device names are not trusted
  if (cls) td.className = cls;
  if (title) td.title = title;
  if (label) td.dataset.label = label;
  tr.append(td);
}

const statTitle = (s, key) => {
  const m = s?.[key];
  return m ? `avg ${formatRate(m.avg)}, min ${formatRate(m.min)}, max ${formatRate(m.max)}` : "";
};

function toggleCell(tr, d) {
  const td = document.createElement("td");
  td.className = "toggle";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "toggle-btn";
  btn.textContent = "\u25be";
  btn.setAttribute("aria-label", `Details for ${d.name}`);
  btn.setAttribute("aria-expanded", openMacs.has(d.mac) ? "true" : "false");
  td.append(btn);
  tr.append(td);
}

function row(d, i) {
  const tr = document.createElement("tr");
  const b = d.stats?.bandwidth_bps;
  tr.dataset.mac = d.mac;
  if (openMacs.has(d.mac)) tr.classList.add("open");
  cell(tr, String(i + 1), "rank");
  cell(tr, d.name, "name");
  cell(tr, d.mac, "mac detail", "", "MAC");
  cell(tr, formatConnection(d.connection), d.connection ? "conn" : "conn dim");
  cell(tr, d.node ?? DASH, d.node ? "unit" : "unit dim");
  cell(tr, formatRate(d.down_bps), "num down", statTitle(d.stats, "down_bps"));
  cell(tr, formatRate(d.up_bps), "num up", statTitle(d.stats, "up_bps"));
  cell(tr, formatRate(d.bandwidth_bps), "num total detail", "", "Total");
  cell(tr, b ? formatRate(b.avg) : DASH, "num avg");
  cell(tr, b ? formatRate(b.min) : DASH, "num min detail", "", "Min 60s");
  cell(tr, b ? formatRate(b.max) : DASH, "num max detail", "", "Max 60s");
  cell(tr, formatSummary(d), "summary"); // shown on narrow screens only
  toggleCell(tr, d);
  return tr;
}

// One handler for every card. Taps only matter in the card layout.
rows.addEventListener("click", (e) => {
  if (!window.matchMedia(NARROW).matches) return;
  const tr = e.target.closest("tr");
  if (!tr?.dataset.mac) return;
  const mac = tr.dataset.mac;
  const nowOpen = !openMacs.has(mac);
  if (nowOpen) openMacs.add(mac); else openMacs.delete(mac);
  tr.classList.toggle("open", nowOpen);
  tr.querySelector(".toggle-btn")?.setAttribute("aria-expanded", String(nowOpen));
});

function showError(text) {
  errorBox.textContent = text;
  errorBox.hidden = false;
}

function handle(body) {
  if (body.devices) {
    rows.replaceChildren(...body.devices.map(row)); // also when stale: keep the latest list
    updated.textContent = `Last update: ${new Date(body.updated_at).toLocaleTimeString()}`;
  }
  demo.hidden = !body.demo;
  if (body.totals) {
    const t = body.totals;
    totals.textContent = `Network: \u2193 ${formatRate(t.down_bps)}  \u2191 ${formatRate(t.up_bps)}  \u00b7  ${t.device_count} devices online`;
    totals.hidden = false;
  }
  if (body.error) {
    showError((MESSAGES[body.error] ?? `Error: ${body.error}`) + (body.devices ? " Showing the last good reading." : ""));
  } else {
    errorBox.hidden = true;
  }
}

async function refresh() {
  let next = DEFAULT_INTERVAL_S;
  try {
    let body;
    try {
      const resp = await fetch("/api/top-devices", { cache: "no-store", signal: AbortSignal.timeout(15000) });
      body = await resp.json();
    } catch (e) {
      showError("Cannot reach the dashboard backend. Showing the last good reading.");
      return;
    }
    if (body.poll_interval_seconds > 0) next = body.poll_interval_seconds;
    try {
      handle(body);
    } catch (e) {
      showError(`Display error: ${e?.message ?? e}`);
    }
  } finally {
    setTimeout(refresh, next * 1000);
  }
}

refresh();
