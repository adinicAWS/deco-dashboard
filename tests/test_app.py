import logging
import string

import httpx
from hypothesis import given, settings, strategies as st

from deco_dashboard.app import create_app, serialize_device
from deco_dashboard.deco_client import (
    AUTH_FAILED,
    BAD_RESPONSE,
    UNREACHABLE,
    DecoClient,
    DecoError,
)
from deco_dashboard.models import Device
from deco_dashboard.poller import Poller
from mock_deco.server import create_app as create_mock

HOST = "http://deco.test"


def dev(i, down=0, up=0):
    return Device(name=f"d{i}", mac=f"AA-BB-CC-DD-EE-{i:02X}", up_bps=up, down_bps=down)


class FakeClient:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = 0

    async def list_clients(self):
        self.calls += 1
        r = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(r, Exception):
            raise r
        return r


def api(client):
    poller = Poller(client, 5)
    app = create_app(poller, start_poller=False)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    return poller, http


async def test_health():
    _, http = api(FakeClient([]))
    r = await http.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_before_first_poll_is_starting():
    _, http = api(FakeClient([]))
    r = await http.get("/api/top-devices")
    assert r.status_code == 503 and r.json() == {"error": "starting"}


async def test_error_with_no_data_exposes_category_only():
    for category, status in ((UNREACHABLE, 503), (AUTH_FAILED, 502), (BAD_RESPONSE, 502)):
        poller, http = api(FakeClient(DecoError(category, "ReadTimeout")))
        await poller.poll_once()
        r = await http.get("/api/top-devices")
        assert r.status_code == status and r.json() == {"error": category}


async def test_top_ten_ordered_with_stats():
    poller, http = api(FakeClient([dev(i, down=i * 10) for i in range(15)]))
    await poller.poll_once()
    body = (await http.get("/api/top-devices")).json()
    assert [d["bandwidth_bps"] for d in body["devices"]] == [140 - 10 * i for i in range(10)]
    assert body["stats_window_seconds"] == 60 and body["poll_interval_seconds"] == 5
    first = body["devices"][0]
    assert first["stats"]["sample_count"] == 1
    assert first["stats"]["down_bps"] == {"min": 140, "max": 140, "avg": 140}
    assert "error" not in body


async def test_cached_data_served_with_error_after_failed_poll():
    poller, http = api(FakeClient([dev(1, down=5)], DecoError(UNREACHABLE)))
    await poller.poll_once()
    first = (await http.get("/api/top-devices")).json()
    await poller.poll_once()
    r = await http.get("/api/top-devices")
    body = r.json()
    assert r.status_code == 200 and body["error"] == UNREACHABLE
    assert body["updated_at"] == first["updated_at"]
    assert body["devices"][0]["name"] == "d1"


async def test_requests_do_not_call_the_deco():
    client = FakeClient([dev(1)])
    poller, http = api(client)
    await poller.poll_once()
    for _ in range(25):
        await http.get("/api/top-devices")
    assert client.calls == 1


# Property 4
@settings(max_examples=100)
@given(st.text(), st.integers(0, 10**12), st.integers(0, 10**12))
def test_serialized_device_has_required_fields(name, up, down):
    d = Device(name=name, mac="AA-BB-CC-DD-EE-01", up_bps=up, down_bps=down)
    out = serialize_device(d, None)
    assert out["name"] == name and out["mac"] == d.mac
    assert out["up_bps"] == up and out["down_bps"] == down
    assert out["bandwidth_bps"] == up + down


# Property 5
@settings(max_examples=100, deadline=None)
@given(st.text(string.ascii_letters + string.digits, min_size=4, max_size=16))
async def test_secrets_never_appear_in_output(token):
    user, password = "usr-" + token, "pw-" + token
    caplog_records = []

    class Capture(logging.Handler):
        def emit(self, record):
            caplog_records.append(record.getMessage())

    handler = Capture()
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.DEBUG)
    try:
        mock = create_mock(user, "other-password", seed=1)
        wrong = httpx.AsyncClient(transport=httpx.ASGITransport(app=mock), timeout=5)

        def boom(request):
            raise httpx.ConnectError("cannot connect to " + request.url.host)

        down = httpx.AsyncClient(transport=httpx.MockTransport(boom))
        junk = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="not json")))
        for http in (wrong, down, junk):
            client = DecoClient(HOST, user, password, http=http)
            poller, web = api(client)
            await poller.poll_once()
            r = await web.get("/api/top-devices")
            assert r.json()["error"] in (UNREACHABLE, AUTH_FAILED, BAD_RESPONSE)
            outputs = [r.text, *caplog_records]
            for text in outputs:
                assert user not in text and password not in text
    finally:
        logging.getLogger().removeHandler(handler)


async def test_one_login_across_many_polls():
    mock = create_mock("admin-user", "pa55", seed=1)
    logins = 0
    inner = httpx.ASGITransport(app=mock)

    class Counting(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            nonlocal logins
            if request.url.params.get("form") == "login":
                logins += 1
            return await inner.handle_async_request(request)

    http = httpx.AsyncClient(transport=Counting(), timeout=5)
    poller = Poller(DecoClient(HOST, "admin-user", "pa55", http=http), 5)
    for _ in range(5):
        await poller.poll_once()
    assert poller.snapshot.error is None and logins == 1


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


async def test_ranked_by_60s_average_not_latest_sample():
    # d1 holds 500. d2 sends 9000, 9000, then 0. Its latest rate is lowest, but its
    # average is (9000*5 + 0*5) / 10 = 4500, so it ranks first.
    clock = Clock()
    polls = [[dev(1, down=500), dev(2, down=v)] for v in (9000, 9000, 0)]
    poller = Poller(FakeClient(*polls), 5, clock=clock)
    app = create_app(poller, start_poller=False)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    for t in (0.0, 5.0, 10.0):
        clock.t = t
        await poller.poll_once()
    devices = (await http.get("/api/top-devices")).json()["devices"]
    assert [d["name"] for d in devices] == ["d2", "d1"]
    assert devices[0]["down_bps"] == 0
    assert devices[0]["stats"]["bandwidth_bps"]["avg"] == 4500


# ---- totals, connection, unit, pages (Req 10, 11, 12) ----
from deco_dashboard.app import compute_totals  # noqa: E402


async def test_totals_cover_all_devices_and_devices_carry_connection_and_unit():
    devs = [
        Device(f"d{i}", f"AA-BB-CC-DD-EE-{i:02X}", up_bps=i, down_bps=i * 10, connection="wifi_5")
        for i in range(15)
    ]
    poller, http = api(FakeClient(devs))
    poller.node_map = {devs[14].mac: "Kitchen"}
    await poller.poll_once()
    body = (await http.get("/api/top-devices")).json()
    assert body["totals"] == {
        "device_count": 15,
        "up_bps": sum(range(15)),
        "down_bps": sum(range(15)) * 10,
        "bandwidth_bps": sum(range(15)) * 11,
    }
    assert len(body["devices"]) == 10
    top = body["devices"][0]
    assert top["name"] == "d14" and top["connection"] == "wifi_5" and top["node"] == "Kitchen"
    assert body["devices"][1]["node"] is None


# Feature: deco-dashboard, Property 11: Network totals equal the sums
@settings(max_examples=100)
@given(st.lists(st.builds(Device, name=st.text(max_size=5), mac=st.text(min_size=1, max_size=5),
                          up_bps=st.integers(0, 10**9), down_bps=st.integers(0, 10**9)), max_size=40))
def test_totals_equal_sums(devs):
    t = compute_totals(devs)
    assert t["device_count"] == len(devs)
    assert t["up_bps"] == sum(d.up_bps for d in devs)
    assert t["down_bps"] == sum(d.down_bps for d in devs)
    assert t["bandwidth_bps"] == t["up_bps"] + t["down_bps"]


async def test_pages_are_served_at_root_and_compact():
    _, http = api(FakeClient([]))
    full = await http.get("/")
    compact = await http.get("/compact")
    assert full.status_code == 200 and 'type="module"' in full.text and "/app.js" in full.text
    assert compact.status_code == 200 and "/compact.js" in compact.text
    for path in ("/app.js", "/style.css", "/format.js", "/compact.js", "/compact.css"):
        assert (await http.get(path)).status_code == 200, path


async def test_compact_page_has_only_the_five_columns():
    _, http = api(FakeClient([]))
    html = (await http.get("/compact")).text
    for word in ("MAC", "Connection", "Deco unit", "Min 60s", "Max 60s", "totals", "Network"):
        assert word not in html, word
    assert html.count("<th") == 6  # thead tag is counted as well: 5 columns


# ---- demo data flag (Req 13) ----
async def test_demo_flag_only_present_for_the_mock():
    for demo in (True, False):
        client = FakeClient([dev(1, down=5)])
        if demo:
            client.demo = True
        poller, http = api(client)
        await poller.poll_once()
        body = (await http.get("/api/top-devices")).json()
        assert ("demo" in body) is demo
        assert body.get("demo", True) is True
