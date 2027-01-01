from pathlib import Path

import pytest

quickjs = pytest.importorskip("quickjs")

SRC = (Path(__file__).parent.parent / "deco_dashboard" / "static" / "format.js").read_text()


def fmt(value):
    ctx = quickjs.Context()
    ctx.eval(SRC)
    return ctx.eval(f"formatRate({value})")


@pytest.mark.parametrize(
    "bytes_per_sec, expected",
    [
        (0, "0 bit/s"),
        (10, "80 bit/s"),
        (125, "1.00 kbit/s"),
        (1250, "10.0 kbit/s"),
        (12_500, "100 kbit/s"),
        (125_000, "1.00 Mbit/s"),
        (16_536_000, "132 Mbit/s"),
        (125_000_000, "1.00 Gbit/s"),
    ],
)
def test_format_rate(bytes_per_sec, expected):
    assert fmt(bytes_per_sec) == expected


@pytest.mark.parametrize("bad", ["-1", "NaN", "Infinity", "null", "'x'"])
def test_format_rate_invalid(bad):
    assert fmt(bad) == "\u2013"


@pytest.mark.parametrize(
    "value, expected",
    [
        ("'wired'", "Wired"),
        ("'wifi_2_4'", "Wi-Fi 2.4 GHz"),
        ("'wifi_5'", "Wi-Fi 5 GHz"),
        ("null", "\u2013"),
        ("undefined", "\u2013"),
        ("'toString'", "\u2013"),
        ("'other'", "\u2013"),
    ],
)
def test_format_connection(value, expected):
    ctx = quickjs.Context()
    ctx.eval(SRC)
    assert ctx.eval(f"formatConnection({value})") == expected


def test_format_summary():
    ctx = quickjs.Context()
    ctx.eval(SRC)
    full = ctx.eval("formatSummary({down_bps: 250000, up_bps: 12500, connection: 'wifi_5', node: 'Kitchen'})")
    assert full == "\u2193 2.00 Mbit/s  \u2191 100 kbit/s \u00b7 Wi-Fi 5 GHz \u00b7 Kitchen"
    bare = ctx.eval("formatSummary({down_bps: 0, up_bps: 0, connection: null, node: null})")
    assert bare == "\u2193 0 bit/s  \u2191 0 bit/s"
