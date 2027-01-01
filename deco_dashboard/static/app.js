// Full page script, for current browsers (ES module, fetch, optional chaining).
// formatRate and formatConnection come from /format.js, loaded as a classic script first.
const DEFAULT_INTERVAL_S = 5;
const $ = (id) => document.getElementById(id);
const rows = $("rows");
const errorBox = $("error");
const updated = $("updated");
const totals = $("totals");
const demo = $("demo");

const MESSAGES = {
  unreachable: "Cannot reach the Deco.",
  auth_failed: "The Deco rejected the login. Check the credentials and restart the dashboard.",
  bad_response: "The Deco sent a response the dashboard could not read.",
  starting: "Starting up. Waiting for the first reading from the Deco.",
};
const DASH = "\u2013";

function cell(tr, text, cls = "", title = "") {
  const td = document.createElement("td");
  td.textContent = text; // textContent: device names are not trusted
  if (cls) td.className = cls;
  if (title) td.title = title;
  tr.append(td);
}

const statTitle = (s, key) => {
  const m = s?.[key];
  return m ? `avg ${formatRate(m.avg)}, min ${formatRate(m.min)}, max ${formatRate(m.max)}` : "";
};

function row(d, i) {
  const tr = document.createElement("tr");
  const b = d.stats?.bandwidth_bps;
  cell(tr, String(i + 1));
  cell(tr, d.name);
  cell(tr, d.mac, "mac");
  cell(tr, formatConnection(d.connection), d.connection ? "" : "dim");
  cell(tr, d.node ?? DASH, d.node ? "" : "dim");
  cell(tr, formatRate(d.down_bps), "num", statTitle(d.stats, "down_bps"));
  cell(tr, formatRate(d.up_bps), "num", statTitle(d.stats, "up_bps"));
  cell(tr, formatRate(d.bandwidth_bps), "num");
  cell(tr, b ? formatRate(b.avg) : DASH, "num");
  cell(tr, b ? formatRate(b.min) : DASH, "num");
  cell(tr, b ? formatRate(b.max) : DASH, "num");
  return tr;
}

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
