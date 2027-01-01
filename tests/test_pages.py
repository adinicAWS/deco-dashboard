"""Run each page's script against a stub page, using real API output."""
import json
from pathlib import Path

import httpx
import pytest

from deco_dashboard.app import create_app
from deco_dashboard.models import Device
from deco_dashboard.poller import Poller

quickjs = pytest.importorskip("quickjs")

STATIC = Path(__file__).parent.parent / "deco_dashboard" / "static"

DOM = """
var timers = [];
function setTimeout(f, ms) { timers.push({ f: f, ms: ms }); }
var NARROW_MATCH = true;
var window = globalThis; // as in a browser, window properties are globals
window.matchMedia = function () { return { matches: NARROW_MATCH }; };
window.addEventListener = function () {};
function clearTimeout() {}
function El(tag) {
  this.tag = tag; this.children = []; this.parent = null; this.hidden = false; this.textContent = "";
  this.className = ""; this.title = ""; this.dataset = {}; this.attrs = {}; this.classes = []; this.handlers = {};
  var self = this;
  this.classList = {
    add: function (c) { if (self.classes.indexOf(c) < 0) self.classes.push(c); },
    remove: function (c) { var i = self.classes.indexOf(c); if (i >= 0) self.classes.splice(i, 1); },
    contains: function (c) { return self.classes.indexOf(c) >= 0; },
    toggle: function (c, force) { if (force) this.add(c); else this.remove(c); },
  };
  Object.defineProperty(this, "firstChild", { get: function () { return this.children[0] || null; } });
}
El.prototype.appendChild = function (c) {
  if (c.frag) { for (var i = 0; i < c.children.length; i++) { c.children[i].parent = this; this.children.push(c.children[i]); } }
  else { c.parent = this; this.children.push(c); }
};
El.prototype.append = function () { for (var i = 0; i < arguments.length; i++) this.appendChild(arguments[i]); };
El.prototype.removeChild = function (c) { this.children.splice(this.children.indexOf(c), 1); };
El.prototype.replaceChildren = function () { this.children = []; this.append.apply(this, arguments); };
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); };
El.prototype.removeAttribute = function (k) { delete this.attrs[k]; };
El.prototype.addEventListener = function (ev, fn) { this.handlers[ev] = fn; };
El.prototype.closest = function (tag) { var n = this; while (n) { if (n.tag === tag) return n; n = n.parent; } return null; };
El.prototype.getBoundingClientRect = function () { return { left: 0, width: 600 }; };
El.prototype.querySelectorAll = function (sel) {
  var cls = sel.slice(1), found = [];
  (function walk(node) {
    for (var i = 0; i < node.children.length; i++) {
      var c = node.children[i];
      var all = " " + c.className + " " + (c.attrs["class"] || "") + " ";
      if (all.indexOf(" " + cls + " ") >= 0) found.push(c);
      walk(c);
    }
  })(this);
  return found;
};
El.prototype.querySelector = function (sel) {
  var cls = sel.slice(1);
  for (var i = 0; i < this.children.length; i++) {
    var c = this.children[i];
    if ((" " + c.className + " ").indexOf(" " + cls + " ") >= 0) return c;
    var deeper = c.querySelector(sel);
    if (deeper) return deeper;
  }
  return null;
};
var els = { rows: new El("tbody"), error: new El("div"), updated: new El("span"), totals: new El("p"), demo: new El("span"), theme: new El("button") };
var STORE = {}; var STORAGE_BROKEN = false;
var localStorage = {
  getItem: function (k) { if (STORAGE_BROKEN) throw new Error("blocked"); return k in STORE ? STORE[k] : null; },
  setItem: function (k, v) { if (STORAGE_BROKEN) throw new Error("blocked"); STORE[k] = v; },
  removeItem: function (k) { if (STORAGE_BROKEN) throw new Error("blocked"); delete STORE[k]; },
};
var document = {
  documentElement: new El("html"),
  getElementById: function (id) { if (!els[id]) els[id] = new El("div"); return els[id]; },
  createElementNS: function (ns, t) { return new El(t); },
  createElement: function (t) { return new El(t); },
  createDocumentFragment: function () { var f = new El("frag"); f.frag = true; return f; },
};
function texts(row) { return row.children.map(function (c) { return c.textContent; }); }
function click(el) { els.rows.handlers.click({ target: el }); }
"""

XHR = """
function XMLHttpRequest() {}
XMLHttpRequest.prototype.open = function (m, u) { this.url = u; };
XMLHttpRequest.prototype.send = function () { this.responseText = API_TEXT; this.onload(); };
"""

FETCH = """
var AbortSignal = { timeout: function () { return null; } };
function fetch() {
  return Promise.resolve({ json: function () { return Promise.resolve(JSON.parse(API_TEXT)); } });
}
"""


@pytest.fixture
async def api_text():
    devs = [
        Device(f"dev{i}", f"AA-BB-CC-DD-EE-{i:02X}", up_bps=i * 100, down_bps=i * 1000,
               connection=("wifi_5", "wifi_2_4", "wired", None)[i % 4])
        for i in range(12)
    ]

    class Client:
        async def list_clients(self):
            return devs

    poller = Poller(Client(), 5)
    poller.node_map = {devs[11].mac: "Kitchen"}
    app = create_app(poller, start_poller=False)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    await poller.poll_once()
    return (await http.get("/api/top-devices")).text


def load(ctx, *files):
    for f in files:
        ctx.eval((STATIC / f).read_text())


def drain(ctx):
    while ctx.execute_pending_job():
        pass


def test_compact_page_draws_five_columns(api_text):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.set("API_TEXT", api_text)
    ctx.eval(XHR)
    load(ctx, "format.js", "compact.js")
    assert ctx.eval("els.rows.children.length") == 10
    assert ctx.eval("els.rows.children[0].children.length") == 5
    assert ctx.eval("els.error.hidden") is True
    assert ctx.eval("els.updated.textContent").startswith("Last update:")


def test_full_page_draws_all_columns_totals_connection_and_unit(api_text):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.set("API_TEXT", api_text)
    ctx.eval(FETCH)
    load(ctx, "theme.js", "format.js", "app.js")
    drain(ctx)
    assert ctx.eval("els.rows.children.length") == 10
    first = json.loads(ctx.eval("JSON.stringify(texts(els.rows.children[0]))"))
    assert len(first) == 13  # 11 table columns, the card summary, and the toggle
    assert first[1] == "dev11" and first[4] == "Kitchen"
    assert first[3] in ("Wi-Fi 5 GHz", "Wi-Fi 2.4 GHz", "Wired", "\u2013")
    totals = ctx.eval("els.totals.textContent")
    assert "12 devices online" in totals and ctx.eval("els.totals.hidden") is False
    assert ctx.eval("els.error.hidden") is True


def test_full_page_reports_network_failure_separately_from_display_errors(api_text):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.eval("var AbortSignal = { timeout: function () { return null; } }; function fetch() { return Promise.reject(new Error('down')); }")
    load(ctx, "theme.js", "format.js", "app.js")
    drain(ctx)
    assert "Cannot reach the dashboard backend" in ctx.eval("els.error.textContent")


def _with_demo(api_text, demo):
    body = json.loads(api_text)
    if demo:
        body["demo"] = True
    return json.dumps(body)


@pytest.mark.parametrize("demo", [True, False])
def test_full_page_shows_demo_label_only_for_demo_data(api_text, demo):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.set("API_TEXT", _with_demo(api_text, demo))
    ctx.eval(FETCH)
    load(ctx, "theme.js", "format.js", "app.js")
    drain(ctx)
    assert ctx.eval("els.demo.hidden") is (not demo)


def test_compact_page_has_no_demo_label():
    assert "demo" not in (STATIC / "compact.html").read_text().lower()
    assert "demo" not in (STATIC / "compact.js").read_text().lower()


def full_page(api_text, narrow=True):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.eval(f"NARROW_MATCH = {'true' if narrow else 'false'};")
    ctx.set("API_TEXT", api_text)
    ctx.eval(FETCH)
    load(ctx, "theme.js", "format.js", "app.js")
    drain(ctx)
    return ctx


def test_card_summary_line(api_text):
    ctx = full_page(api_text)
    summary = ctx.eval("els.rows.children[0].children[11].textContent")
    assert summary.startswith("\u2193 ") and "\u2191 " in summary and summary.endswith("Kitchen")


def test_tapping_a_card_opens_it_and_tapping_again_closes_it(api_text):
    ctx = full_page(api_text)
    assert ctx.eval("els.rows.children[0].classList.contains('open')") is False
    ctx.eval("click(els.rows.children[0].children[1])")  # tap the name
    assert ctx.eval("els.rows.children[0].classList.contains('open')") is True
    assert ctx.eval("els.rows.children[0].children[12].children[0].attrs['aria-expanded']") == "true"
    ctx.eval("click(els.rows.children[0].children[12].children[0])")  # press the toggle button
    assert ctx.eval("els.rows.children[0].classList.contains('open')") is False
    assert ctx.eval("els.rows.children[0].children[12].children[0].attrs['aria-expanded']") == "false"


def test_open_card_stays_open_after_a_refresh(api_text):
    ctx = full_page(api_text)
    mac = ctx.eval("els.rows.children[2].dataset.mac")
    ctx.eval("click(els.rows.children[2].children[1])")
    ctx.eval("timers.shift().f()")  # the next automatic refresh rebuilds every row
    drain(ctx)
    opened = json.loads(ctx.eval("JSON.stringify(els.rows.children.map(function (r) { return [r.dataset.mac, r.classList.contains('open')]; }))"))
    assert [m for m, is_open in opened if is_open] == [mac]
    button = ctx.eval("els.rows.children.filter(function (r) { return r.dataset.mac === '%s'; })[0].children[12].children[0].attrs['aria-expanded']" % mac)
    assert button == "true"


def test_tapping_does_nothing_in_the_wide_layout(api_text):
    ctx = full_page(api_text, narrow=False)
    ctx.eval("click(els.rows.children[0].children[1])")
    assert ctx.eval("els.rows.children[0].classList.contains('open')") is False


def test_stylesheet_breakpoint_matches_the_script():
    import re

    css = (STATIC / "style.css").read_text()
    js = (STATIC / "app.js").read_text()
    assert re.search(r"@media \(max-width: 700px\)", css)
    assert 'const NARROW = "(max-width: 700px)"' in js


def theme_ctx(api_text, stored=None, broken=False):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    if stored:
        ctx.eval(f"STORE['deco-theme'] = '{stored}';")
    if broken:
        ctx.eval("STORAGE_BROKEN = true;")
    ctx.set("API_TEXT", api_text)
    ctx.eval(FETCH)
    load(ctx, "theme.js", "format.js", "app.js")
    drain(ctx)
    return ctx


def attr(ctx):
    return ctx.eval("document.documentElement.attrs['data-theme'] || 'auto'")


def test_theme_button_cycles_auto_light_dark_and_remembers(api_text):
    ctx = theme_ctx(api_text)
    assert attr(ctx) == "auto" and ctx.eval("els.theme.textContent") == "Theme: Auto"
    seen = []
    for _ in range(3):
        ctx.eval("els.theme.handlers.click()")
        seen.append((attr(ctx), ctx.eval("els.theme.textContent"), ctx.eval("STORE['deco-theme'] || 'auto'")))
    assert seen == [
        ("light", "Theme: Light", "light"),
        ("dark", "Theme: Dark", "dark"),
        ("auto", "Theme: Auto", "auto"),
    ]


def test_saved_theme_is_applied_before_the_page_script_runs(api_text):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.eval("STORE['deco-theme'] = 'dark';")
    load(ctx, "theme.js")  # only the head script, no app.js yet
    assert attr(ctx) == "dark"


@pytest.mark.parametrize("stored", ["purple", "", "AUTO"])
def test_invalid_saved_theme_falls_back_to_auto(api_text, stored):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.eval(f"STORE['deco-theme'] = {json.dumps(stored)};")
    load(ctx, "theme.js")
    assert attr(ctx) == "auto"


def test_page_works_when_storage_is_blocked(api_text):
    ctx = theme_ctx(api_text, broken=True)
    assert ctx.eval("els.rows.children.length") == 10
    ctx.eval("els.theme.handlers.click()")
    assert attr(ctx) == "light"  # still applies for this visit


def test_stylesheet_forces_the_scheme_for_light_and_dark():
    css = (STATIC / "style.css").read_text()
    assert ':root[data-theme="light"] { color-scheme: light; }' in css
    assert ':root[data-theme="dark"] { color-scheme: dark; }' in css


def test_compact_page_has_no_theme_button():
    for f in ("compact.html", "compact.js", "compact.css"):
        assert "theme" not in (STATIC / f).read_text().lower(), f
