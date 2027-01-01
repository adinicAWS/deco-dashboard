import json
from pathlib import Path

import pytest

quickjs = pytest.importorskip("quickjs")

STATIC = Path(__file__).parent.parent / "deco_dashboard" / "static"


def ctx():
    c = quickjs.Context()
    c.eval((STATIC / "format.js").read_text() + (STATIC / "chart-model.js").read_text())
    return c


def js(c, expr):
    return json.loads(c.eval(f"JSON.stringify({expr})"))


@pytest.mark.parametrize("value, expected", [(0, 1), (-5, 1), (0.7, 1), (1, 1), (1.1, 2), (3, 5), (5, 5), (5.1, 10), (73, 100), (1234567, 2000000)])
def test_nice_max(value, expected):
    assert ctx().eval(f"niceMax({value})") == expected


def point(hour, down=0, up=0, seconds=3600, avg=None, peak=None):
    p = {"hour": hour, "down_bytes": down, "up_bytes": up, "seconds": seconds, "avg": None, "min": None, "max": None}
    if seconds:
        p["avg"] = {"down_bps": avg[0], "up_bps": avg[1], "total_bps": sum(avg)}
        p["min"] = {"down_bps": 0, "up_bps": 0, "total_bps": 0}
        p["max"] = {"down_bps": peak, "up_bps": 0, "total_bps": peak}
    return p


def test_data_view_stacks_bytes_and_marks_empty_hours():
    pts = [point("2026-12-31T10:00:00Z", 900, 100, avg=(1, 1), peak=5), point("2026-12-31T11:00:00Z", seconds=0)]
    m = js(ctx(), f"chartModel({json.dumps(pts)}, 'data')")
    assert [(b["down"], b["up"], b["peak"], b["empty"]) for b in m["bars"]] == [(900, 100, None, False), (0, 0, None, True)]
    assert m["yMax"] == 1000 and m["ticks"] == [0, 250, 500, 750, 1000] and m["empty"] is False


def test_speed_view_uses_average_rates_and_the_highest_total_as_peak():
    pts = [point("2026-12-31T10:00:00Z", 1, 1, avg=(400, 100), peak=1500)]
    m = js(ctx(), f"chartModel({json.dumps(pts)}, 'speed')")
    (bar,) = m["bars"]
    assert (bar["down"], bar["up"], bar["peak"]) == (400, 100, 1500)
    assert m["yMax"] == 2000  # the peak sets the scale, not only the bar


def test_model_with_no_data_is_empty_and_still_valid():
    pts = [point("2026-12-31T10:00:00Z", seconds=0)]
    m = js(ctx(), f"chartModel({json.dumps(pts)}, 'data')")
    assert m["empty"] is True and m["yMax"] == 1


def hours(n):
    return [{"hour": f"2026-12-{1 + i // 24:02d}T{i % 24:02d}:00:00Z"} for i in range(n)]


def test_x_labels_are_sparse_and_in_order():
    c = ctx()
    day = js(c, f"xLabels({json.dumps(hours(24))}, '24h')")
    assert len(day) == 6 and [l["index"] for l in day] == sorted(l["index"] for l in day)
    week = js(c, f"xLabels({json.dumps(hours(168))}, '7d')")
    assert 6 <= len(week) <= 8
    month = js(c, f"xLabels({json.dumps(hours(720))}, '30d')")
    assert 4 <= len(month) <= 8


def test_describe_hour_includes_data_and_all_three_rates():
    p = point("2026-12-31T10:00:00Z", 52_000_000, 900_000, seconds=3540, avg=(14690, 254), peak=610_000)
    text = ctx().eval(f"describeHour({json.dumps(p)}, formatBytes, formatRate)")
    for word in ("Data", "52.0 MB", "Avg", "Max", "Min", "total"):
        assert word in text, word
    empty = ctx().eval(f"describeHour({json.dumps(point('2026-12-31T10:00:00Z', seconds=0))}, formatBytes, formatRate)")
    assert empty.endswith("no data")


@pytest.mark.parametrize("value, expected", [(0, "0 B"), (999, "999 B"), (1000, "1.00 kB"), (999_600, "1.00 MB"),
                                             (52_000_000, "52.0 MB"), (1.2e12, "1.20 TB"), (-1, "\u2013")])
def test_format_bytes(value, expected):
    assert ctx().eval(f"formatBytes({value})") == expected
