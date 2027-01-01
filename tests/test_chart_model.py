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


def point(minute, down=0, up=0, seconds=60, avg=None, peak=None):
    p = {"minute": minute, "down_bytes": down, "up_bytes": up, "seconds": seconds, "avg": None, "min": None, "max": None}
    if seconds:
        p["avg"] = {"down_bps": avg[0], "up_bps": avg[1], "total_bps": sum(avg)}
        p["min"] = {"down_bps": 0, "up_bps": 0, "total_bps": 0}
        p["max"] = {"down_bps": peak, "up_bps": 0, "total_bps": peak}
    return p


def test_data_view_stacks_bytes_and_marks_empty_minutes():
    pts = [point("2026-12-31T10:00:00Z", 900, 100, avg=(1, 1), peak=5), point("2026-12-31T10:01:00Z", seconds=0)]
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
    m = js(ctx(), f"chartModel({json.dumps([point('2026-12-31T10:00:00Z', seconds=0)])}, 'data')")
    assert m["empty"] is True and m["yMax"] == 1


GEOMETRY = "{ left: 0, top: 0, width: 10, height: 100 }"


def paths(points, view):
    c = ctx()
    return js(c, f"chartPaths(chartModel({json.dumps(points)}, '{view}'), {GEOMETRY})")


def test_one_point_draws_a_step_from_the_baseline():
    out = paths([point("2026-12-31T10:00:00Z", 500, 500, avg=(500, 0), peak=1000)], "data")  # the scale is 0 to 1000
    assert out["down"] == "M0.0,100.0L0.0,50.0L10.0,50.0L10.0,100.0Z"  # half way up
    assert out["peak"] == "" and out["slot"] == 10  # the data view has no peak line


def test_up_area_sits_on_the_down_area():
    out = paths([point("2026-12-31T10:00:00Z", 500, 250, avg=(1, 1), peak=5)], "data")
    # from the top of the download (y=50) up to the top of both (y=25), across, and back down
    assert out["up"] == "M0.0,50.0L0.0,25.0L10.0,25.0L10.0,50.0L0.0,50.0Z"


def test_gaps_break_the_shapes_and_the_peak_line():
    pts = [point("2026-12-31T10:0%d:00Z" % i, 100, 0, avg=(100, 0), peak=100) for i in range(2)]
    pts += [point("2026-12-31T10:02:00Z", seconds=0)]
    pts += [point("2026-12-31T10:03:00Z", 100, 0, avg=(100, 0), peak=100)]
    out = paths(pts, "speed")
    assert out["down"].count("M") == 2 and out["down"].count("Z") == 2  # two runs, so two shapes
    assert out["up"].count("M") == 2 and out["peak"].count("M") == 2


def test_a_full_day_needs_the_same_three_shapes_as_one_point():
    pts = [point(f"2026-12-31T{i // 60:02d}:{i % 60:02d}:00Z", 100 + i, 10, avg=(100 + i, 10), peak=200) for i in range(1440)]
    out = paths(pts, "speed")
    assert out["down"].count("M") == 1 and out["up"].count("M") == 1 and out["peak"].count("M") == 1
    assert len(out["down"]) < 40_000  # a few tens of kB of path data at most


@pytest.mark.parametrize("x, expected", [(50, 0), (50.1, 0), (57.9, 0), (58, 1), (50 + 3 * 8 + 1, 3), (49.9, -1), (50 + 10 * 8, -1), (1000, -1)])
def test_pointer_index(x, expected):
    assert ctx().eval(f"pointerIndex({x}, 50, 8, 10)") == expected


def minutes(n):
    return [{"minute": f"2026-12-{1 + i // 1440:02d}T{(i // 60) % 24:02d}:{i % 60:02d}:00Z"} for i in range(n)]


def test_x_labels_are_every_four_hours():
    labels = js(ctx(), f"xLabels({json.dumps(minutes(1440))})")
    assert 5 <= len(labels) <= 7  # 6 for a whole-hour offset, and at the window edges one more or fewer
    assert all(l["text"].endswith(":00") for l in labels)
    assert [l["index"] for l in labels] == sorted(l["index"] for l in labels)


def test_describe_minute_includes_data_and_all_three_rates():
    p = point("2026-12-31T10:14:00Z", 52_000_000, 900_000, seconds=55, avg=(14690, 254), peak=610_000)
    text = ctx().eval(f"describeMinute({json.dumps(p)}, formatBytes, formatRate)")
    for word in ("Data", "52.0 MB", "Avg", "Max", "Min", "total"):
        assert word in text, word
    empty = ctx().eval(f"describeMinute({json.dumps(point('2026-12-31T10:14:00Z', seconds=0))}, formatBytes, formatRate)")
    assert empty.endswith("no data")


@pytest.mark.parametrize("value, expected", [(0, "0 B"), (999, "999 B"), (1000, "1.00 kB"), (999_600, "1.00 MB"),
                                             (52_000_000, "52.0 MB"), (1.2e12, "1.20 TB"), (-1, "\u2013")])
def test_format_bytes(value, expected):
    assert ctx().eval(f"formatBytes({value})") == expected
