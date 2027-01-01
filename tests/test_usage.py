import asyncio
import sqlite3

import httpx
import pytest
from hypothesis import given, settings, strategies as st

import deco_dashboard.usage as usage
from deco_dashboard.app import _usage_loop, create_app
from deco_dashboard.models import Device
from deco_dashboard.poller import Poller
from deco_dashboard.usage import KEEP_SECONDS, MINUTE, WINDOW_MINUTES, UsageStore, UsageTracker

BASE = 1_798_761_600  # a Unix time that is exactly on a minute (and an hour)
A, B = "AA-BB-CC-DD-EE-01", "AA-BB-CC-DD-EE-02"


def dev(mac=A, up=0, down=0, name="x"):
    return Device(name=name, mac=mac, up_bps=up, down_bps=down)


def make(tmp_path, interval=5):
    tracker = UsageTracker(interval)
    store = UsageStore(tmp_path / "usage.db", tracker)
    assert store.open()
    return tracker, store


def series(store, mac=A, now=BASE):
    return store.series(mac, now)


def counted(points):
    return [p for p in points if p["seconds"]]


# ---------- recording ----------
def test_interval_bytes_are_rate_times_time(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(up=1000, down=2000)], 0.0, BASE)
    assert counted(series(s)) == []  # the first sample has no interval yet
    t.record([dev(up=1000, down=2000)], 5.0, BASE + 5)
    (p,) = counted(series(s))
    assert (p["up_bytes"], p["down_bytes"], p["seconds"]) == (5000, 10000, 5)
    assert p["avg"] == {"up_bps": 1000, "down_bps": 2000, "total_bps": 3000}
    assert p["min"] == p["max"] == p["avg"]


def test_a_gap_counts_nothing_and_not_a_zero(tmp_path):
    t, s = make(tmp_path)
    for mono in (0, 5, 40, 45):  # 35 seconds between the second and third poll
        t.record([dev(up=0, down=100)], float(mono), BASE + mono)
    (p,) = counted(series(s))
    assert p["seconds"] == 10 and p["down_bytes"] == 1000  # 0->5 and 40->45 only
    assert p["avg"]["down_bps"] == 100  # not diluted by the gap


def test_bytes_go_to_the_minute_of_the_poll_that_ends_the_interval(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(down=100)], 0.0, BASE + MINUTE - 5)
    t.record([dev(down=100)], 5.0, BASE + MINUTE)  # ends exactly on the next minute
    pts = series(s, now=BASE + MINUTE)
    assert [p["seconds"] for p in pts[-2:]] == [0, 5]


def test_the_series_is_always_the_last_1440_minutes(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(down=1)], 0.0, BASE)
    t.record([dev(down=1)], 5.0, BASE + 5)
    pts = series(s, now=BASE + 30)
    assert len(pts) == WINDOW_MINUTES == 1440
    assert pts[-1]["minute"] == "2027-01-01T00:00:00Z" and pts[0]["minute"] == "2026-12-31T00:01:00Z"
    assert pts[-1]["seconds"] == 5 and all(p["seconds"] == 0 for p in pts[:-1])
    # 24 hours later that minute has moved out of the window
    later = series(s, now=BASE + 24 * 3600 + 30)
    assert len(later) == 1440 and counted(later) == []


def test_absent_device_gets_nothing_and_network_row_sums_devices(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(A, up=10, down=100), dev(B, up=0, down=300)], 0.0, BASE)
    t.record([dev(A, up=10, down=900), dev(B, up=0, down=50)], 5.0, BASE + 5)
    t.record([dev(A, up=10, down=100)], 10.0, BASE + 10)  # B absent
    a, b, net = (counted(series(s, mac=m))[0] for m in (A, B, None))
    assert b["seconds"] == 5 and a["seconds"] == 10 and net["seconds"] == 10
    assert net["up_bytes"] == a["up_bytes"] + b["up_bytes"]
    assert net["down_bytes"] == a["down_bytes"] + b["down_bytes"]
    # Counted polls: the second has a network total of 910 + 50 = 960, the third has 110 (B absent).
    assert net["max"]["total_bps"] == 960 and net["min"]["total_bps"] == 110


# Feature: deco-dashboard, Property 19: The network row is the whole network
@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(st.integers(0, 50), st.integers(0, 50), st.integers(0, 50), st.integers(0, 50)),
                min_size=2, max_size=40))
def test_network_peak_is_the_highest_poll_total(tmp_path_factory, steps):
    t, s = make(tmp_path_factory.mktemp("u"))
    for i, (ua, da, ub, db) in enumerate(steps):
        t.record([dev(A, ua, da), dev(B, ub, db)], i * 5.0, BASE + i * 5)  # spans several minutes
    now = BASE + len(steps) * 5
    net = counted(series(s, mac=None, now=now))
    poll_totals = [ua + da + ub + db for ua, da, ub, db in steps[1:]]  # counted polls
    assert max(p["max"]["total_bps"] for p in net) == max(poll_totals)
    assert min(p["min"]["total_bps"] for p in net) == min(poll_totals)
    per_device_peaks = sum(max(p["max"]["total_bps"] for p in counted(series(s, mac=m, now=now))) for m in (A, B))
    assert max(p["max"]["total_bps"] for p in net) <= per_device_peaks


# Feature: deco-dashboard, Property 18: Rates are consistent
@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 12), st.integers(0, 10**6), st.integers(0, 10**6)), min_size=2, max_size=60))
def test_rates_are_consistent(tmp_path_factory, steps):
    t, s = make(tmp_path_factory.mktemp("u"))
    mono, prev, expected = 0.0, None, {}  # minute -> list of (up, down, dt) that were counted
    for dt, up, down in steps:
        mono += dt
        wall = BASE + mono
        t.record([dev(up=up, down=down)], mono, wall)
        if prev is not None and dt <= 10:
            expected.setdefault(int(wall // MINUTE * MINUTE), []).append((up, down, dt))
        prev = mono
    now = BASE + mono
    start = int(now // MINUTE * MINUTE) - (WINDOW_MINUTES - 1) * MINUTE
    pts = series(s, now=now)
    for minute, samples in expected.items():
        p = pts[(minute - start) // MINUTE]
        secs = sum(dt for _, _, dt in samples)
        assert p["seconds"] == secs
        assert p["up_bytes"] == sum(u * dt for u, _, dt in samples)
        assert p["max"]["up_bps"] == max(u for u, _, _ in samples)
        assert p["min"]["down_bps"] == min(d for _, d, _ in samples)
        assert p["max"]["total_bps"] == max(u + d for u, d, _ in samples)
        for k in ("up_bps", "down_bps", "total_bps"):
            assert p["min"][k] <= p["avg"][k] <= p["max"][k]


# ---------- flushing, reading, restarts ----------
def _play(steps, store_dir, flush_points):
    t, s = make(store_dir)
    mono = 0.0
    for i, (dt, up, down) in enumerate(steps):
        mono += dt
        t.record([dev(A, up, down), dev(B, down, up)], mono, BASE + mono)
        if i in flush_points:
            assert s.flush(BASE + mono)
    return s, mono


# Feature: deco-dashboard, Property 15: Flushing does not change the results
@settings(max_examples=60, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 12), st.integers(0, 10**5), st.integers(0, 10**5)), min_size=2, max_size=40),
       st.sets(st.integers(0, 39), max_size=8))
def test_flushing_does_not_change_results(tmp_path_factory, steps, flush_points):
    plain, mono = _play(steps, tmp_path_factory.mktemp("a"), set())
    flushed, _ = _play(steps, tmp_path_factory.mktemp("b"), flush_points)
    now = BASE + mono
    for mac in (A, B, None):
        assert plain.series(mac, now) == flushed.series(mac, now)
    assert plain.devices(now) == flushed.devices(now)


# Feature: deco-dashboard, Property 16: Series covers the range
@settings(max_examples=60, deadline=None)
@given(st.integers(0, 10**7), st.lists(st.integers(1, 10), min_size=2, max_size=40))
def test_series_has_1440_minutes_and_sums_to_the_total(tmp_path_factory, offset, dts):
    t, s = make(tmp_path_factory.mktemp("u"))
    mono = 0.0
    start_wall = BASE + offset % 5000
    for dt in dts:
        mono += dt
        t.record([dev(up=7, down=13)], mono, start_wall + mono)
    now = start_wall + mono
    pts = s.series(A, now)
    assert len(pts) == 1440
    stamps = [p["minute"] for p in pts]
    assert stamps == sorted(stamps) and len(set(stamps)) == 1440
    total = next(d for d in s.devices(now)["devices"] if d["mac"] == A)
    assert sum(p["up_bytes"] for p in pts) == total["up_bytes"]
    assert sum(p["down_bytes"] for p in pts) == total["down_bytes"]


def test_flush_adds_to_existing_rows_and_never_counts_twice(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(up=1, down=10)], 0.0, BASE)
    t.record([dev(up=1, down=10)], 5.0, BASE + 5)
    assert s.flush(BASE + 5) and s.flush(BASE + 5)  # the second flush has nothing to add
    t.record([dev(up=1, down=10)], 10.0, BASE + 10)
    assert s.flush(BASE + 10)
    assert counted(series(s, now=BASE + 10))[0]["down_bytes"] == 100
    rows = s._conn.execute("SELECT COUNT(*) FROM usage_minute WHERE mac = ?", (A,)).fetchone()[0]
    assert rows == 1


def test_restart_continues_the_history_but_counts_no_time_while_stopped(tmp_path):
    t, s = make(tmp_path)
    for mono in (0, 5):
        t.record([dev(down=100)], float(mono), BASE + mono)
    assert s.flush(BASE + 5)
    s.close()
    t2, s2 = make(tmp_path)  # the app was down, then started again
    t2.record([dev(down=100)], 0.0, BASE + 600)  # first sample after the restart: nothing counted
    pts = counted(series(s2, now=BASE + 600))
    assert [p["seconds"] for p in pts] == [5]  # the history from before the restart is still there
    t2.record([dev(down=100)], 5.0, BASE + 605)
    assert sorted(p["seconds"] for p in counted(series(s2, now=BASE + 605))) == [5, 5]


def test_names_survive_and_devices_are_ranked(tmp_path):
    t, s = make(tmp_path)
    for mono in (0, 5):
        t.record([dev(A, down=10, name="Old TV"), dev(B, down=500, name="Laptop")], float(mono), BASE + mono)
    assert s.flush(BASE + 5)
    t.record([dev(B, down=500, name="Laptop")], 10.0, BASE + 10)  # A has left
    out = s.devices(BASE + 10)
    assert [d["name"] for d in out["devices"]] == ["Laptop", "Old TV"]
    # Network bytes are the sum of the devices' bytes: poll 5 has A 10*5 and B 500*5, poll 10 has only B 500*5.
    assert out["network"]["down_bytes"] == 50 + 2500 + 2500


# Feature: deco-dashboard, Property 17: Old rows are deleted and only old rows
@settings(max_examples=60, deadline=None)
@given(st.lists(st.integers(0, 40 * 60), min_size=1, max_size=30))
def test_flush_deletes_exactly_the_rows_older_than_26_hours(tmp_path_factory, ages_in_minutes):
    t, s = make(tmp_path_factory.mktemp("u"))
    now = BASE + 100 * 86400
    with s.tracker.lock:
        for i, age in enumerate(ages_in_minutes):
            s._conn.execute(
                "INSERT OR REPLACE INTO usage_minute VALUES (?, ?, 1, 1, 1, 0, 0, 0, 0, 0, 0)",
                (int(now // MINUTE * MINUTE) - age * MINUTE, f"M{i}"),
            )
        s._conn.commit()
    assert s.flush(now)
    cutoff = int(now // MINUTE * MINUTE) - KEEP_SECONDS
    left = {r[0] for r in s._conn.execute("SELECT minute FROM usage_minute").fetchall()}
    expected = {int(now // MINUTE * MINUTE) - a * MINUTE for a in ages_in_minutes}
    assert left == {m for m in expected if m >= cutoff}


def test_the_old_hourly_table_is_dropped_when_the_database_is_opened(tmp_path):
    path = tmp_path / "usage.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE usage (hour INTEGER, mac TEXT)")
    conn.execute("INSERT INTO usage VALUES (1, 'x')")
    conn.commit()
    conn.close()
    tracker = UsageTracker(5)
    store = UsageStore(path, tracker)
    assert store.open()
    tables = {r[0] for r in store._conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "usage" not in tables and {"usage_minute", "devices"} <= tables


# ---------- failures ----------
def test_unopenable_database_keeps_polling_and_reports_unavailable(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    tracker = UsageTracker(5)
    store = UsageStore(blocker / "usage.db", tracker)  # the parent is a file
    assert store.open() is False and store.available is False
    tracker.record([dev(down=1)], 0.0, BASE)
    tracker.record([dev(down=1)], 5.0, BASE + 5)
    assert store.flush(BASE + 5) is False
    assert counted(store.series(A, BASE + 5))[0]["seconds"] == 5  # still served from memory


def test_failed_write_keeps_counts_and_recovers(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(down=10)], 0.0, BASE)
    t.record([dev(down=10)], 5.0, BASE + 5)
    s._conn.close()  # the next write fails
    assert s.flush(BASE + 5) is False and s.available is False
    assert counted(s.series(A, BASE + 5))[0]["down_bytes"] == 50  # not lost
    assert s.flush(BASE + 5) is True and s.available is True  # reconnects
    assert counted(s.series(A, BASE + 5))[0]["down_bytes"] == 50  # not doubled
    assert t.buckets == {}


def test_memory_limit_drops_the_oldest_minutes_first(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "MAX_PENDING_BUCKETS", 4)
    t = UsageTracker(5)
    for i in range(6):  # a bucket for A and one for the network, in three different minutes
        t.record([dev(down=1)], i * 5.0, BASE + (i // 2) * MINUTE + (i % 2) * 5)
    assert len(t.buckets) <= 4 and min(m for m, _ in t.buckets) > BASE


# ---------- API ----------
def api(tmp_path, tracker=None, store=None, now=BASE + 20):
    if store is None:
        tracker, store = make(tmp_path)
    poller = Poller(type("C", (), {})(), 5, usage=tracker)
    app = create_app(poller, start_poller=False, store=store, wall_time=lambda: now)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    return tracker, store, http


async def test_series_and_devices_endpoints(tmp_path):
    t, s, http = api(tmp_path)
    for mono in (0, 5, 10):
        t.record([dev(A, up=1, down=10, name="TV")], float(mono), BASE + mono)  # not flushed yet
    r = await http.get("/api/usage/series", params={"mac": A.lower().replace("-", ":")})
    body = r.json()
    assert r.status_code == 200 and body["estimate"] is True and body["history_available"] is True
    assert body["mac"] == A and len(body["points"]) == 1440 and "range" not in body
    assert body["points"][-1]["down_bytes"] == 100  # includes usage that is not flushed yet
    net = (await http.get("/api/usage/series")).json()
    assert net["mac"] is None and len(net["points"]) == 1440
    dv = (await http.get("/api/usage/devices")).json()
    assert dv["devices"] == [{"name": "TV", "mac": A, "up_bytes": 10, "down_bytes": 100}]
    assert dv["network"] == {"up_bytes": 10, "down_bytes": 100}


async def test_bad_mac_gets_400(tmp_path):
    _, _, http = api(tmp_path)
    for mac in ("not-a-mac", "*", "AA-BB"):
        r = await http.get("/api/usage/series", params={"mac": mac})
        assert r.status_code == 400 and r.json() == {"error": "bad_request"}, mac


async def test_history_unavailable_is_reported_while_serving_memory(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    tracker = UsageTracker(5)
    store = UsageStore(blocker / "usage.db", tracker)
    store.open()
    _, _, http = api(tmp_path, tracker, store)
    body = (await http.get("/api/usage/series")).json()
    assert body["history_available"] is False and len(body["points"]) == 1440


async def test_usage_is_not_served_when_turned_off(tmp_path):
    poller = Poller(type("C", (), {})(), 5)
    app = create_app(poller, start_poller=False)  # no store
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    for path in ("/api/usage/series", "/api/usage/devices"):
        r = await http.get(path)
        assert r.status_code == 404 and r.json() == {"error": "usage_disabled"}


async def test_environment_setup_and_usage_enabled_setting(tmp_path, monkeypatch):
    env = {"DECO_HOST": "deco.test", "DECO_USERNAME": "admin", "DECO_PASSWORD": "pw", "DATA_DIR": str(tmp_path)}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("USAGE_ENABLED", "false")
    assert create_app().state.poller.usage is None
    monkeypatch.setenv("USAGE_ENABLED", "true")
    assert create_app().state.poller.usage is not None
    monkeypatch.delenv("USAGE_ENABLED")
    assert create_app().state.poller.usage is not None  # on by default


async def test_background_loop_flushes_and_deletes_old_rows(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(down=10)], 0.0, BASE)
    t.record([dev(down=10)], 5.0, BASE + 5)
    s._conn.execute("INSERT INTO usage_minute VALUES (?, 'OLD', 1, 1, 1, 0, 0, 0, 0, 0, 0)", (BASE - 30 * 3600,))
    s._conn.commit()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(_usage_loop(s, lambda: float(BASE + 5), interval=0.01), 0.3)
    assert t.buckets == {}  # flushed
    assert s._conn.execute("SELECT COUNT(*) FROM usage_minute WHERE mac = 'OLD'").fetchone()[0] == 0  # deleted
    assert sqlite3.connect(tmp_path / "usage.db").execute("SELECT COUNT(*) FROM usage_minute").fetchone()[0] >= 2
