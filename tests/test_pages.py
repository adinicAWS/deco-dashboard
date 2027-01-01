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
function setTimeout(f, ms) { timers.push(ms); }
function El(tag) {
  this.tag = tag; this.children = []; this.hidden = false; this.textContent = ""; this.className = ""; this.title = "";
  Object.defineProperty(this, "firstChild", { get: function () { return this.children[0] || null; } });
}
El.prototype.appendChild = function (c) {
  if (c.frag) { for (var i = 0; i < c.children.length; i++) this.children.push(c.children[i]); } else this.children.push(c);
};
El.prototype.append = function () { for (var i = 0; i < arguments.length; i++) this.appendChild(arguments[i]); };
El.prototype.removeChild = function (c) { this.children.splice(this.children.indexOf(c), 1); };
El.prototype.replaceChildren = function () { this.children = []; this.append.apply(this, arguments); };
var els = { rows: new El("tbody"), error: new El("div"), updated: new El("span"), totals: new El("p"), demo: new El("span") };
var document = {
  getElementById: function (id) { return els[id]; },
  createElement: function (t) { return new El(t); },
  createDocumentFragment: function () { var f = new El("frag"); f.frag = true; return f; },
};
function texts(row) { return row.children.map(function (c) { return c.textContent; }); }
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
    load(ctx, "format.js", "app.js")
    drain(ctx)
    assert ctx.eval("els.rows.children.length") == 10
    first = json.loads(ctx.eval("JSON.stringify(texts(els.rows.children[0]))"))
    assert len(first) == 11
    assert first[1] == "dev11" and first[4] == "Kitchen"
    assert first[3] in ("Wi-Fi 5 GHz", "Wi-Fi 2.4 GHz", "Wired", "\u2013")
    totals = ctx.eval("els.totals.textContent")
    assert "12 devices online" in totals and ctx.eval("els.totals.hidden") is False
    assert ctx.eval("els.error.hidden") is True


def test_full_page_reports_network_failure_separately_from_display_errors(api_text):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.eval("var AbortSignal = { timeout: function () { return null; } }; function fetch() { return Promise.reject(new Error('down')); }")
    load(ctx, "format.js", "app.js")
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
    load(ctx, "format.js", "app.js")
    drain(ctx)
    assert ctx.eval("els.demo.hidden") is (not demo)


def test_compact_page_has_no_demo_label():
    assert "demo" not in (STATIC / "compact.html").read_text().lower()
    assert "demo" not in (STATIC / "compact.js").read_text().lower()
