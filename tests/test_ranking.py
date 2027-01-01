from hypothesis import given, settings
from hypothesis import strategies as st

from deco_dashboard.models import Device, normalize_mac
from deco_dashboard.ranking import top_devices

macs = st.integers(0, 2**48 - 1).map(lambda n: normalize_mac(f"{n:012x}"))
devices = st.builds(
    Device,
    name=st.text(max_size=10),
    mac=macs,
    up_bps=st.integers(0, 10**9),
    down_bps=st.integers(0, 10**9),
)
# Small bandwidth range to force plenty of ties.
tied_devices = st.builds(
    Device, name=st.just("d"), mac=macs, up_bps=st.integers(0, 3), down_bps=st.integers(0, 3)
)
device_lists = st.lists(st.one_of(devices, tied_devices), max_size=40)


# Feature: deco-dashboard, Property 1: Result size and membership
@settings(max_examples=100)
@given(device_lists)
def test_result_size_and_membership(devs):
    result = top_devices(devs)
    assert len(result) == min(len(devs), 10)
    assert all(d in devs for d in result)


# Feature: deco-dashboard, Property 2: Ordering with deterministic tie-break
@settings(max_examples=100)
@given(st.lists(tied_devices, max_size=40))
def test_ordering_and_tie_break(devs):
    result = top_devices(devs)
    for a, b in zip(result, result[1:]):
        assert a.bandwidth_bps >= b.bandwidth_bps
        if a.bandwidth_bps == b.bandwidth_bps:
            assert a.mac <= b.mac


# Feature: deco-dashboard, Property 3: Top selection is maximal
@settings(max_examples=100)
@given(st.lists(tied_devices, max_size=40))
def test_top_selection_is_maximal(devs):
    result = top_devices(devs)
    if not result:
        return
    lowest = min(d.bandwidth_bps for d in result)
    remaining = list(devs)
    for d in result:
        remaining.remove(d)
    assert all(d.bandwidth_bps <= lowest for d in remaining)


def test_fewer_than_ten_returns_all():
    devs = [Device("a", "AA-00-00-00-00-01", 1, 1), Device("b", "AA-00-00-00-00-02", 5, 5)]
    assert [d.name for d in top_devices(devs)] == ["b", "a"]


def test_limit_is_ten():
    devs = [Device(str(i), normalize_mac(f"{i:012x}"), i, 0) for i in range(25)]
    result = top_devices(devs)
    assert len(result) == 10
    assert result[0].up_bps == 24


def test_tie_break_by_mac_ascending():
    devs = [Device("z", "BB-00-00-00-00-00", 1, 1), Device("a", "AA-00-00-00-00-00", 2, 0)]
    assert [d.mac for d in top_devices(devs)] == ["AA-00-00-00-00-00", "BB-00-00-00-00-00"]


def test_normalize_mac():
    assert normalize_mac("aa:bb:cc:dd:ee:01") == "AA-BB-CC-DD-EE-01"
    assert normalize_mac("aabbccddee01") == "AA-BB-CC-DD-EE-01"


def test_custom_score_overrides_current_bandwidth():
    a = Device("a", "AA-00-00-00-00-01", up_bps=0, down_bps=1000)
    b = Device("b", "AA-00-00-00-00-02", up_bps=0, down_bps=1)
    scores = {a.mac: 5.0, b.mac: 50.0}
    assert top_devices([a, b], score=lambda d: scores[d.mac]) == [b, a]
    assert top_devices([a, b], score=lambda d: 1.0) == [a, b]  # tie: MAC ascending
