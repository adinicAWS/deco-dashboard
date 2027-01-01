"""The usage section of the full page, run against a stub page."""
import json
from pathlib import Path

import pytest

from deco_dashboard.usage import Bucket, point
from tests.test_pages import DOM, drain, load

quickjs = pytest.importorskip("quickjs")

STATIC = Path(__file__).parent.parent / "deco_dashboard" / "static"
BASE = 1_798_761_600
MAC = "AA-BB-CC-DD-EE-01"


def series_body(history=True, with_data=True):
    pts = []
    for i in range(1440):
        b = None
        if with_data and (i >= 1437 or 600 <= i < 660):  # a busy hour in the middle and the last 3 minutes
            b = Bucket()
            b.add(100, 2000 + i, 30)
            b.add(900, 9000, 30)  # a burst inside the minute, so the maximum is above the average
        pts.append(point(BASE - (1439 - i) * 60, b))
    return {"estimate": True, "history_available": history, "mac": None, "points": pts}


DEVICES = {"estimate": True, "history_available": True,
           "network": {"up_bytes": 1, "down_bytes": 2},
           "devices": [{"name": "TV", "mac": MAC, "up_bytes": 10, "down_bytes": 2_000_000},
                       {"name": "<b>Phone</b>", "mac": "AA-BB-CC-DD-EE-02", "up_bytes": 5, "down_bytes": 100}]}

FETCH = """
var FETCH_LOG = [];
function fetch(url) {
  FETCH_LOG.push(url);
  var r = ROUTE(url);
  return Promise.resolve({ status: r.status, json: function () { return Promise.resolve(r.body); } });
}
"""


def page(series=None, devices=DEVICES, status=200):
    ctx = quickjs.Context()
    ctx.eval(DOM)
    ctx.set("SERIES", json.dumps(series or series_body()))
    ctx.set("DEVICES", json.dumps(devices))
    ctx.set("STATUS", status)
    ctx.eval("""function ROUTE(url) {
        var body = url.indexOf("/series") >= 0 ? JSON.parse(SERIES) : JSON.parse(DEVICES);
        return { status: STATUS, body: body };
    }""")
    ctx.eval(FETCH)
    load(ctx, "format.js", "chart-model.js", "usage.js")
    drain(ctx)
    return ctx


def count(ctx, cls):
    return ctx.eval(f"els['usage-chart'].querySelectorAll('.{cls}').length")


def overlay(ctx):
    return json.loads(ctx.eval("""(function () {
        var o = els['usage-chart'].querySelectorAll('.overlay')[0];
        return JSON.stringify([Number(o.attrs.x), Number(o.attrs.width)]);
    })()"""))


def test_the_chart_is_a_few_shapes_however_many_points():
    ctx = page()
    assert count(ctx, "area-down") == 1 and count(ctx, "area-up") == 1 and count(ctx, "overlay") == 1
    assert count(ctx, "peak-line") == 0  # only the speed view draws it
    assert ctx.eval("els['usage-chart'].children[0].children.length") < 40  # not thousands of bars
    assert ctx.eval("els['usage-message'].hidden") is True


def test_the_page_asks_only_for_the_last_24_hours():
    ctx = page()
    log = json.loads(ctx.eval("JSON.stringify(FETCH_LOG)"))
    assert log == ["/api/usage/series", "/api/usage/devices"]
    html = (STATIC / "index.html").read_text()
    assert "usage-r-" not in html and "7 days" not in html and "30 days" not in html


def test_clicking_the_chart_shows_the_minute_under_the_pointer():
    ctx = page()
    x, width = overlay(ctx)
    ctx.eval(f"els['usage-chart'].handlers.click({{ clientX: {x + width - 0.5}, target: els['usage-chart'] }})")  # the last minute
    text = ctx.eval("els['usage-readout'].textContent")
    assert "Data" in text and "Max" in text and "Min" in text and "no data" not in text
    marker = ctx.eval("els['usage-chart'].querySelectorAll('.sel-line')[0].attrs.visibility")
    assert marker == "visible"
    ctx.eval(f"els['usage-chart'].handlers.click({{ clientX: {x + 0.5}, target: els['usage-chart'] }})")  # the first minute
    assert ctx.eval("els['usage-readout'].textContent").endswith("no data")
    ctx.eval(f"els['usage-chart'].handlers.click({{ clientX: {x - 5}, target: els['usage-chart'] }})")  # outside the plot
    assert ctx.eval("els['usage-readout'].textContent").endswith("no data")  # unchanged


def test_mouse_movement_shows_details_but_touch_movement_does_not():
    ctx = page()
    x, width = overlay(ctx)
    ctx.eval(f"els['usage-chart'].handlers.pointermove({{ clientX: {x + width - 0.5}, pointerType: 'touch', target: els['usage-chart'] }})")
    assert "Hover over or tap" in ctx.eval("els['usage-readout'].textContent")
    ctx.eval(f"els['usage-chart'].handlers.pointermove({{ clientX: {x + width - 0.5}, pointerType: 'mouse', target: els['usage-chart'] }})")
    assert "Data" in ctx.eval("els['usage-readout'].textContent")


def test_speed_view_draws_the_peak_line_without_new_requests():
    ctx = page()
    ctx.eval("els['usage-v-speed'].handlers.click()")
    assert count(ctx, "peak-line") == 1 and ctx.eval("els['usage-peak-key'].hidden") is False
    assert ctx.eval("els['usage-v-speed'].attrs['aria-pressed']") == "true"
    assert ctx.eval("els['usage-v-data'].attrs['aria-pressed']") == "false"
    assert ctx.eval("FETCH_LOG.length") == 2  # switching the view asks for nothing new
    assert ctx.eval("els['usage-chart'].querySelectorAll('.peak-line')[0].attrs.d").count("M") == 2  # two runs of data


def test_choosing_a_device_reloads_for_that_device():
    ctx = page()
    ctx.eval("els['usage-rows'].handlers.click({ target: els['usage-rows'].children[0].children[0] })")
    drain(ctx)
    series = [u for u in json.loads(ctx.eval("JSON.stringify(FETCH_LOG)")) if "/series" in u]
    assert series[-1] == f"/api/usage/series?mac={MAC}"
    assert ctx.eval("els['usage-rows'].children[0].classList.contains('selected')") is True


def test_device_names_are_shown_as_text():
    assert page().eval("els['usage-rows'].children[1].children[0].textContent") == "<b>Phone</b>"


def test_messages_for_off_unavailable_and_empty():
    off = page(status=404)
    assert "turned off" in off.eval("els['usage-message'].textContent") and off.eval("els['usage-message'].hidden") is False
    down = page(series=series_body(history=False))
    assert "could not be saved" in down.eval("els['usage-message'].textContent")
    assert count(down, "area-down") == 1  # still draws what it has
    none = page(series=series_body(with_data=False))
    assert "No usage recorded yet" in none.eval("els['usage-message'].textContent")


def test_device_choice_is_the_whole_network_then_names_in_alphabetical_order():
    devices = dict(DEVICES, devices=[
        {"name": "tv", "mac": "AA-BB-CC-DD-EE-03", "up_bytes": 1, "down_bytes": 900},   # biggest user, but sorted by name
        {"name": "Laptop", "mac": "AA-BB-CC-DD-EE-04", "up_bytes": 1, "down_bytes": 50},
        {"name": "phone", "mac": "AA-BB-CC-DD-EE-05", "up_bytes": 1, "down_bytes": 10},
        {"name": "Cam 10", "mac": "AA-BB-CC-DD-EE-06", "up_bytes": 1, "down_bytes": 5},
        {"name": "Cam 2", "mac": "AA-BB-CC-DD-EE-07", "up_bytes": 1, "down_bytes": 4},
    ])
    ctx = page(devices=devices)
    options = json.loads(ctx.eval("JSON.stringify(els['usage-device'].children.map(function (o) { return o.textContent; }))"))
    assert options == ["Whole network", "Cam 2", "Cam 10", "Laptop", "phone", "tv"]
    assert ctx.eval("els['usage-device'].children[0].value") == ""
    table = json.loads(ctx.eval("JSON.stringify(els['usage-rows'].children.map(function (r) { return r.children[0].textContent; }))"))
    assert table[0] == "tv"  # the table below still ranks by usage


def test_selected_device_stays_in_the_choice_when_it_leaves_the_list():
    ctx = page()
    ctx.eval("els['usage-rows'].handlers.click({ target: els['usage-rows'].children[1].children[0] })")
    ctx.set("DEVICES", json.dumps(dict(DEVICES, devices=DEVICES["devices"][:1])))  # the chosen device is gone
    drain(ctx)
    ctx.eval("timers.shift().f()")
    drain(ctx)
    options = json.loads(ctx.eval("JSON.stringify(els['usage-device'].children.map(function (o) { return o.value; }))"))
    assert options[0] == "" and "AA-BB-CC-DD-EE-02" in options and ctx.eval("els['usage-device'].value") == "AA-BB-CC-DD-EE-02"


def test_y_axis_labels_are_never_wider_than_the_space_reserved_for_them():
    # Rates of tens of Mbit/s give labels like "40.0 Mbit/s", which used to be cut off on the left.
    big = series_body()
    for p in big["points"]:
        if p["seconds"]:
            for key in ("avg", "min", "max"):
                p[key] = {"down_bps": 5_000_000, "up_bps": 100_000, "total_bps": 5_100_000}
    ctx = page(series=big)
    ctx.eval("els['usage-v-speed'].handlers.click()")
    labels = json.loads(ctx.eval("""JSON.stringify(els['usage-chart'].querySelectorAll('.axis-text')
        .filter(function (t) { return t.attrs['text-anchor'] === 'end'; })
        .map(function (t) { return [t.textContent, Number(t.attrs.x)]; }))"""))
    assert len(labels) == 5
    for text, x in labels:
        assert x >= len(text) * 6.4, (text, x)  # the text ends at x, so it needs this much room to its left
    assert any(len(text) >= 10 for text, _ in labels)  # the case that used to be clipped


def test_compact_page_is_unchanged_by_usage():
    for f in ("compact.html", "compact.js", "compact.css"):
        assert "usage" not in (STATIC / f).read_text().lower(), f
