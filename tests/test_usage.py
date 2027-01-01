import asyncio
import sqlite3

import httpx
import pytest
from hypothesis import given, settings, strategies as st

import deco_dashboard.usage as usage
from deco_dashboard.app import _usage_loop, create_app
from deco_dashboard.models import Device
from deco_dashboard.poller import Poller
from deco_dashboard.usage import HOUR, NETWORK, UsageStore, UsageTracker

BASE = 1_798_761_600  # a Unix time that is exactly on an hour
A, B = "AA-BB-CC-DD-EE-01", "AA-BB-CC-DD-EE-02"


def dev(mac=A, up=0, down=0, name="x"):
    return Device(name=name, mac=mac, up_bps=up, down_bps=down)


def make(tmp_path, interval=5):
    tracker = UsageTracker(interval)
    store = UsageStore(tmp_path / "usage.db", tracker)
    assert store.open()
    return tracker, store


def series(store, hours=24, mac=A, now=BASE):
    return store.series(hours, mac, now)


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


def test_bytes_go_to_the_hour_of_the_poll_that_ends_the_interval(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(down=100)], 0.0, BASE + HOUR - 5)
    t.record([dev(down=100)], 5.0, BASE + HOUR)  # ends exactly on the next hour
    pts = series(s, 2, now=BASE + HOUR)
    assert [p["seconds"] for p in pts] == [0, 5]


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
                min_size=2, max_size=20))
def test_network_peak_is_the_highest_poll_total(tmp_path_factory, steps):
    t, s = make(tmp_path_factory.mktemp("u"))
    for i, (ua, da, ub, db) in enumerate(steps):
        t.record([dev(A, ua, da), dev(B, ub, db)], i * 5.0, BASE + i * 5)
    net = counted(series(s, mac=None))[0]
    poll_totals = [ua + da + ub + db for ua, da, ub, db in steps[1:]]  # counted polls
    assert net["max"]["total_bps"] == max(poll_totals) and net["min"]["total_bps"] == min(poll_totals)
    per_device_peaks = 0
    for m in (A, B):
        per_device_peaks += counted(series(s, mac=m))[0]["max"]["total_bps"]
    assert net["max"]["total_bps"] <= per_device_peaks


# Feature: deco-dashboard, Property 18: Hourly rates are consistent
@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 12), st.integers(0, 10**6), st.integers(0, 10**6)), min_size=2, max_size=40))
def test_hourly_rates_are_consistent(tmp_path_factory, steps):
    t, s = make(tmp_path_factory.mktemp("u"))
    mono, prev, expected = 0.0, None, {}  # hour -> list of (up, down, dt) that were counted
    for dt, up, down in steps:
        mono += dt
        wall = BASE + mono
        t.record([dev(up=up, down=down)], mono, wall)
        if prev is not None and dt <= 10:
            expected.setdefault(int(wall // HOUR * HOUR), []).append((up, down, dt))
        prev = mono
    for h, samples in expected.items():
        (p,) = [q for q in series(s, 24, now=h) if q["seconds"]][-1:] or [None]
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
            assert s.flush()
    return s, mono


# Feature: deco-dashboard, Property 15: Flushing does not change the results
@settings(max_examples=60, deadline=None)
@given(st.lists(st.tuples(st.integers(1, 12), st.integers(0, 10**5), st.integers(0, 10**5)), min_size=2, max_size=30),
       st.sets(st.integers(0, 29), max_size=8))
def test_flushing_does_not_change_results(tmp_path_factory, steps, flush_points):
    plain, mono = _play(steps, tmp_path_factory.mktemp("a"), set())
    flushed, _ = _play(steps, tmp_path_factory.mktemp("b"), flush_points)
    now = BASE + mono
    for mac in (A, B, None):
        assert plain.series(24, mac, now) == flushed.series(24, mac, now)
    assert plain.devices(24, now) == flushed.devices(24, now)


# Feature: deco-dashboard, Property 16: Series covers the range
@settings(max_examples=60, deadline=None)
@given(st.sampled_from(sorted(usage.RANGES)), st.integers(0, 10**7), st.lists(st.integers(1, 10), min_size=2, max_size=20))
def test_series_has_one_point_per_hour_and_sums_to_the_total(tmp_path_factory, rng, offset, dts):
    t, s = make(tmp_path_factory.mktemp("u"))
    mono = 0.0
    for dt in dts:
        mono += dt
        t.record([dev(up=7, down=13)], mono, BASE + offset % 5000 + mono)
    now = BASE + offset % 5000 + mono
    pts = s.series(usage.RANGES[rng], A, now)
    assert len(pts) == usage.RANGES[rng]
    stamps = [p["hour"] for p in pts]
    assert stamps == sorted(stamps) and len(set(stamps)) == len(stamps)
    dev_total = next(d for d in s.devices(usage.RANGES[rng], now)["devices"] if d["mac"] == A)
    assert sum(p["up_bytes"] for p in pts) == dev_total["up_bytes"]
    assert sum(p["down_bytes"] for p in pts) == dev_total["down_bytes"]


def test_flush_adds_to_existing_rows_and_never_counts_twice(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(up=1, down=10)], 0.0, BASE)
    t.record([dev(up=1, down=10)], 5.0, BASE + 5)
    assert s.flush() and s.flush()  # the second flush has nothing to add
    t.record([dev(up=1, down=10)], 10.0, BASE + 10)
    assert s.flush()
    assert counted(series(s))[0]["down_bytes"] == 100
    rows = s._conn.execute("SELECT COUNT(*) FROM usage WHERE mac = ?", (A,)).fetchone()[0]
    assert rows == 1


def test_restart_continues_the_history_but_counts_no_time_while_stopped(tmp_path):
    t, s = make(tmp_path)
    for mono in (0, 5):
        t.record([dev(down=100)], float(mono), BASE + mono)
    assert s.flush()
    s.close()
    t2, s2 = make(tmp_path)  # the app was down, then started again
    t2.record([dev(down=100)], 0.0, BASE + 600)  # first sample after the restart: nothing counted
    assert counted(series(s2, now=BASE + 600))[0]["seconds"] == 5
    t2.record([dev(down=100)], 5.0, BASE + 605)
    assert counted(series(s2, now=BASE + 605))[0]["seconds"] == 10


def test_names_survive_and_devices_are_ranked(tmp_path):
    t, s = make(tmp_path)
    for mono in (0, 5):
        t.record([dev(A, down=10, name="Old TV"), dev(B, down=500, name="Laptop")], float(mono), BASE + mono)
    assert s.flush()
    t.record([dev(B, down=500, name="Laptop")], 10.0, BASE + 10)  # A has left
    out = s.devices(24, BASE + 10)
    assert [d["name"] for d in out["devices"]] == ["Laptop", "Old TV"]
    # Network bytes are the sum of the devices' bytes: poll 5 has A 10*5 and B 500*5, poll 10 has only B 500*5.
    assert out["network"]["down_bytes"] == 50 + 2500 + 2500


# Feature: deco-dashboard, Property 17: Retention removes only old rows
@settings(max_examples=60, deadline=None)
@given(st.lists(st.integers(0, 400), min_size=1, max_size=30), st.integers(1, 365))
def test_prune_deletes_exactly_the_old_rows(tmp_path_factory, ages_in_days, retention):
    t, s = make(tmp_path_factory.mktemp("u"))
    now = BASE + 400 * 86400
    with s.tracker.lock:
        for i, age in enumerate(ages_in_days):
            hour = int((now - age * 86400) // HOUR * HOUR)
            s._conn.execute(
                "INSERT OR REPLACE INTO usage VALUES (?, ?, 1, 1, 1, 0, 0, 0, 0, 0, 0)", (hour, f"M{i}")
            )
        s._conn.commit()
    s.prune(now, retention)
    cutoff = int((now - retention * 86400) // HOUR * HOUR)
    left = {r[0] for r in s._conn.execute("SELECT hour FROM usage").fetchall()}
    expected = {int((now - a * 86400) // HOUR * HOUR) for a in ages_in_days}
    assert left == {h for h in expected if h >= cutoff}


# ---------- failures ----------
def test_unopenable_database_keeps_polling_and_reports_unavailable(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    tracker = UsageTracker(5)
    store = UsageStore(blocker / "usage.db", tracker)  # the parent is a file
    assert store.open() is False and store.available is False
    tracker.record([dev(down=1)], 0.0, BASE)
    tracker.record([dev(down=1)], 5.0, BASE + 5)
    assert store.flush() is False
    assert counted(store.series(24, A, BASE + 5))[0]["seconds"] == 5  # still served from memory


def test_failed_write_keeps_counts_and_recovers(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(down=10)], 0.0, BASE)
    t.record([dev(down=10)], 5.0, BASE + 5)
    s._conn.close()  # the next write fails
    assert s.flush() is False and s.available is False
    assert counted(s.series(24, A, BASE + 5))[0]["down_bytes"] == 50  # not lost
    assert s.flush() is True and s.available is True  # reconnects
    assert counted(s.series(24, A, BASE + 5))[0]["down_bytes"] == 50  # not doubled
    assert t.buckets == {}


def test_memory_limit_drops_the_oldest_hours_first(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "MAX_PENDING_BUCKETS", 4)
    t = UsageTracker(5)
    for i in range(6):  # one bucket for A and one for the network, in three different hours
        t.record([dev(down=1)], i * 5.0, BASE + (i // 2) * HOUR + (i % 2) * 5)
    assert len(t.buckets) <= 4 and min(h for h, _ in t.buckets) > BASE


# ---------- API ----------
def api(tmp_path, tracker=None, store=None, retention=365, now=BASE + 20):
    if store is None:
        tracker, store = make(tmp_path)
    poller = Poller(type("C", (), {})(), 5, usage=tracker)
    app = create_app(poller, start_poller=False, store=store, retention_days=retention, wall_time=lambda: now)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    return tracker, store, http


async def test_series_and_devices_endpoints(tmp_path):
    t, s, http = api(tmp_path)
    for mono in (0, 5, 10):
        t.record([dev(A, up=1, down=10, name="TV")], float(mono), BASE + mono)  # not flushed yet
    r = await http.get("/api/usage/series", params={"range": "24h", "mac": A.lower().replace("-", ":")})
    body = r.json()
    assert r.status_code == 200 and body["estimate"] is True and body["history_available"] is True
    assert body["mac"] == A and len(body["points"]) == 24
    assert body["points"][-1]["down_bytes"] == 100  # includes usage that is not flushed yet
    net = (await http.get("/api/usage/series", params={"range": "7d"})).json()
    assert net["mac"] is None and len(net["points"]) == 168
    dv = (await http.get("/api/usage/devices", params={"range": "30d"})).json()
    assert dv["devices"] == [{"name": "TV", "mac": A, "up_bytes": 10, "down_bytes": 100}]
    assert dv["network"] == {"up_bytes": 10, "down_bytes": 100}


async def test_bad_requests_get_400(tmp_path):
    _, _, http = api(tmp_path)
    for path, params in (
        ("/api/usage/series", {"range": "1y"}),
        ("/api/usage/series", {"range": "7d", "mac": "not-a-mac"}),
        ("/api/usage/series", {"range": "7d", "mac": "*"}),
        ("/api/usage/devices", {"range": "bogus"}),
    ):
        r = await http.get(path, params=params)
        assert r.status_code == 400 and r.json() == {"error": "bad_request"}, (path, params)


async def test_history_unavailable_is_reported_while_serving_memory(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    tracker = UsageTracker(5)
    store = UsageStore(blocker / "usage.db", tracker)
    store.open()
    _, _, http = api(tmp_path, tracker, store)
    body = (await http.get("/api/usage/series", params={"range": "24h"})).json()
    assert body["history_available"] is False and len(body["points"]) == 24


async def test_usage_is_not_served_when_turned_off(tmp_path):
    poller = Poller(type("C", (), {})(), 5)
    app = create_app(poller, start_poller=False)  # no store
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    for path in ("/api/usage/series", "/api/usage/devices"):
        r = await http.get(path)
        assert r.status_code == 404 and r.json() == {"error": "usage_disabled"}


async def test_environment_setup_and_retention_zero(tmp_path, monkeypatch):
    env = {"DECO_HOST": "deco.test", "DECO_USERNAME": "admin", "DECO_PASSWORD": "pw", "DATA_DIR": str(tmp_path)}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("USAGE_RETENTION_DAYS", "0")
    off = create_app()
    assert off.state.poller.usage is None
    monkeypatch.setenv("USAGE_RETENTION_DAYS", "30")
    on = create_app()
    assert on.state.poller.usage is not None


async def test_background_loop_flushes_and_prunes(tmp_path):
    t, s = make(tmp_path)
    t.record([dev(down=10)], 0.0, BASE)
    t.record([dev(down=10)], 5.0, BASE + 5)
    old = int((BASE - 400 * 86400) // HOUR * HOUR)
    s._conn.execute("INSERT INTO usage VALUES (?, 'OLD', 1, 1, 1, 0, 0, 0, 0, 0, 0)", (old,))
    s._conn.commit()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(_usage_loop(s, 365, lambda: float(BASE), interval=0.01), 0.3)
    assert t.buckets == {}  # flushed
    assert s._conn.execute("SELECT COUNT(*) FROM usage WHERE mac = 'OLD'").fetchone()[0] == 0  # pruned
    assert sqlite3.connect(tmp_path / "usage.db").execute("SELECT COUNT(*) FROM usage").fetchone()[0] >= 2
