from hypothesis import given, settings, strategies as st

from deco_dashboard.models import Device
from deco_dashboard.stats import StatsStore


def dev(mac="AA-BB-CC-DD-EE-01", up=0, down=0):
    return Device(name="x", mac=mac, up_bps=up, down_bps=down)


def test_single_sample():
    s = StatsStore(5)
    s.record([dev(up=10, down=20)], 100.0)
    r = s.stats_for("AA-BB-CC-DD-EE-01", 100.0)
    assert r.sample_count == 1
    assert (r.up.min, r.up.max, r.up.avg) == (10, 10, 10)
    assert r.bandwidth.avg == 30


def test_time_weighted_average():
    s = StatsStore(5)
    # values 0, 100 (4s after), 200 (1s after): weights 4 and 1
    for t, v in [(0, 0), (4, 100), (5, 200)]:
        s.record([dev(down=v)], float(t))
    r = s.stats_for("AA-BB-CC-DD-EE-01", 5.0)
    assert r.down.avg == (100 * 4 + 200 * 1) / 5
    assert (r.down.min, r.down.max) == (0, 200)


def test_long_gap_is_excluded_not_zero():
    s = StatsStore(5)
    for t in (0, 5, 10, 40, 45):  # 30s gap between 10 and 40
        s.record([dev(down=100)], float(t))
    assert s.stats_for("AA-BB-CC-DD-EE-01", 45.0).down.avg == 100


def test_old_samples_dropped_and_idle_device_removed():
    s = StatsStore(5)
    s.record([dev()], 0.0)
    assert s.stats_for("AA-BB-CC-DD-EE-01", 60.0).sample_count == 1
    assert s.stats_for("AA-BB-CC-DD-EE-01", 60.1) is None
    assert s.tracked_macs() == set()


def test_absent_device_gets_no_sample():
    s = StatsStore(5)
    s.record([dev("A"), dev("B")], 0.0)
    s.record([dev("A")], 5.0)
    assert s.stats_for("A", 5.0).sample_count == 2
    assert s.stats_for("B", 5.0).sample_count == 1


samples = st.lists(
    st.tuples(st.floats(0.1, 20), st.integers(0, 10**9), st.integers(0, 10**9)),
    min_size=1,
    max_size=40,
)


@settings(max_examples=200)
@given(samples)
def test_bounds_and_window_membership(steps):
    s = StatsStore(5)
    t, times = 0.0, []
    for dt, up, down in steps:
        t += dt
        times.append(t)
        s.record([dev(up=up, down=down)], t)
    r = s.stats_for("AA-BB-CC-DD-EE-01", t)
    in_window = [x for x in times if x >= t - 60]
    assert r.sample_count == len(in_window)
    for m in (r.up, r.down, r.bandwidth):
        assert m.min - 1e-6 <= m.avg <= m.max + 1e-6


@settings(max_examples=100)
@given(st.integers(0, 10**6), st.floats(11, 50))
def test_gap_does_not_change_average(value, gap):
    def run(g):
        s = StatsStore(5)
        t = 0.0
        for _ in range(3):
            s.record([dev(down=value)], t)
            t += 5
        t += g
        for _ in range(3):
            s.record([dev(down=value)], t)
            t += 5
        return s.stats_for("AA-BB-CC-DD-EE-01", t - 5).down.avg
    assert abs(run(gap) - value) < 1e-6
