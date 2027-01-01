import httpx
import pytest
import respx

from deco_dashboard.deco_client import (
    AUTH_FAILED,
    BAD_RESPONSE,
    UNREACHABLE,
    DecoClient,
    DecoError,
)
from mock_deco.server import create_app

HOST = "http://deco.test"
PASSWORD = "pa55-secret"
USERNAME = "admin-user"


def make(password=PASSWORD):
    app = create_app(USERNAME, PASSWORD, seed=1)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), timeout=5)
    return DecoClient(HOST, USERNAME, password, http=http), app.state.mock


async def test_login_and_list_clients_parsed():
    client, mock = make()
    devices = await client.list_clients()
    assert len(devices) == len(mock.devices)
    first = devices[0]
    assert first.name == "Laptop"
    assert first.mac == "AA-BB-CC-00-00-00"  # normalized from aa:bb:...
    assert first.up_bps >= 0 and first.down_bps > 0
    assert len(mock.sessions) == 1


async def test_session_reused_between_calls():
    client, mock = make()
    await client.list_clients()
    await client.list_clients()
    assert len(mock.sessions) == 1


async def test_relogin_once_when_session_expires():
    client, mock = make()
    await client.list_clients()
    (old_stok,) = mock.sessions
    mock.expire_sessions()
    devices = await client.list_clients()
    assert devices
    (new_stok,) = mock.sessions
    assert new_stok != old_stok


async def test_persistent_expiry_gives_auth_failed(monkeypatch):
    client, mock = make()

    class Forgetful(dict):
        def __setitem__(self, k, v):  # sessions are never remembered
            pass

    mock.sessions = Forgetful()
    with pytest.raises(DecoError) as ei:
        await client.list_clients()
    assert ei.value.category == AUTH_FAILED


async def test_wrong_password_is_auth_failed_without_leaking_secrets():
    client, _ = make(password="wrong-password-123")
    with pytest.raises(DecoError) as ei:
        await client.list_clients()
    assert ei.value.category == AUTH_FAILED
    for secret in ("wrong-password-123", PASSWORD, USERNAME):
        assert secret not in str(ei.value)
        assert secret not in repr(ei.value)


@respx.mock
@pytest.mark.parametrize("exc", [httpx.ConnectError("boom"), httpx.ReadTimeout("slow")])
async def test_unreachable(exc):
    respx.post(url__startswith=HOST).mock(side_effect=exc)
    client = DecoClient(HOST, USERNAME, PASSWORD, http=httpx.AsyncClient())
    with pytest.raises(DecoError) as ei:
        await client.list_clients()
    assert ei.value.category == UNREACHABLE
    assert PASSWORD not in str(ei.value)


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json=[1, 2, 3]),
        httpx.Response(500, text="oops"),
        httpx.Response(200, json={"error_code": -1}),
        httpx.Response(200, json={"result": {"unexpected": True}}),
    ],
)
async def test_malformed_response(response):
    respx.post(url__startswith=HOST).mock(return_value=response)
    client = DecoClient(HOST, USERNAME, PASSWORD, http=httpx.AsyncClient())
    with pytest.raises(DecoError) as ei:
        await client.list_clients()
    assert ei.value.category == BAD_RESPONSE


@respx.mock
async def test_forbidden_login_is_auth_failed():
    respx.post(url__startswith=HOST).mock(return_value=httpx.Response(403))
    client = DecoClient(HOST, USERNAME, PASSWORD, http=httpx.AsyncClient())
    with pytest.raises(DecoError) as ei:
        await client.list_clients()
    assert ei.value.category == AUTH_FAILED


async def test_malformed_client_entry_is_bad_response():
    client, mock = make()
    mock.client_list = lambda: [{"name": "x", "up_speed": 1, "down_speed": 1}]  # no mac
    with pytest.raises(DecoError) as ei:
        await client.list_clients()
    assert ei.value.category == BAD_RESPONSE


async def test_speed_units_converted_to_bytes_per_second():
    client, mock = make()
    mock.client_list = lambda: [
        {"mac": "aa:bb:cc:dd:ee:01", "name": "", "up_speed": 8, "down_speed": 80}
    ]
    (d,) = await client.list_clients()
    assert (d.up_bps, d.down_bps) == (1000, 10000)
    assert d.name == "AA-BB-CC-DD-EE-01"  # falls back to MAC when unnamed


# ---- connection, offline filter, Deco units (Req 11, 12) ----
import base64  # noqa: E402

from hypothesis import given, settings, strategies as st  # noqa: E402

from deco_dashboard.deco_client import (  # noqa: E402
    SESSION_EXPIRED_REASON,
    _SessionExpired,
    parse_client_list,
    parse_connection,
)


def raw_client(mac="aa:bb:cc:dd:ee:01", online=True, **extra):
    return {
        "mac": mac,
        "name": base64.b64encode(b"x").decode(),
        "up_speed": 1,
        "down_speed": 2,
        "online": online,
        **extra,
    }


async def test_connection_parsed_from_client_list():
    client, _ = make()
    devices = await client.list_clients()
    assert {d.connection for d in devices} == {"wifi_5", "wifi_2_4", "wired"}


async def test_units_partition_the_clients():
    client, _ = make()
    everyone = {d.mac for d in await client.list_clients()}
    nodes = await client.list_nodes()
    assert {n.name for n in nodes} == {"Living Room", "Kitchen", "Bedroom"}
    seen: set[str] = set()
    for n in nodes:
        macs = await client.list_node_clients(n.mac)
        assert macs and not (macs & seen)
        seen |= macs
    assert seen == everyone


async def test_unit_read_logs_in_again_once_after_expiry():
    client, mock = make()
    nodes = await client.list_nodes()
    mock.expire_sessions()
    assert await client.list_node_clients(nodes[0].mac)


async def test_session_ending_twice_is_auth_failed_with_reason():
    client, _ = make()
    await client.list_clients()

    async def expired(*args, **kwargs):
        raise _SessionExpired

    client._read_once = expired
    with pytest.raises(DecoError) as ei:
        await client.list_nodes()
    assert ei.value.category == AUTH_FAILED and ei.value.reason == SESSION_EXPIRED_REASON


# Feature: deco-dashboard, Property 12: Offline Devices are excluded
@settings(max_examples=100)
@given(st.lists(st.tuples(st.integers(0, 2**32), st.booleans()), max_size=30, unique_by=lambda t: t[0]))
def test_offline_clients_are_excluded(entries):
    raw = [raw_client(mac=f"aa:bb:cc:{n >> 8 & 255:02x}:{n & 255:02x}:01", online=online) for n, online in entries]
    parsed = parse_client_list(raw)
    assert len(parsed) == sum(1 for _, online in entries if online)


# Feature: deco-dashboard, Property 13: Connection mapping is total
@settings(max_examples=200)
@given(st.one_of(st.none(), st.text(), st.integers()), st.one_of(st.none(), st.text(), st.integers()))
def test_connection_mapping_is_total(wire, conn):
    assert parse_connection(wire, conn) in ("wired", "wifi_2_4", "wifi_5", None)


def test_connection_mapping_examples():
    assert parse_connection("wireless", "band5") == "wifi_5"
    assert parse_connection("wireless", "band2_4") == "wifi_2_4"
    assert parse_connection("wired", "wired") == "wired"
    assert parse_connection("wired", None) == "wired"
    assert parse_connection(None, None) is None


async def test_mock_reply_sets_demo_and_an_untagged_reply_does_not():
    client, mock = make()
    assert client.demo is False
    await client.list_clients()
    assert client.demo is True

    # A reply without the tag, as a real Deco sends it.
    real_reply = type(mock)._reply

    def untagged(key, iv, body):
        if isinstance(body.get("result"), dict):
            body["result"].pop("mock", None)
        return real_reply(key, iv, body)

    mock._reply = untagged
    untagged_client = DecoClient(HOST, USERNAME, PASSWORD, http=client._http)  # same mock server
    await untagged_client.list_clients()
    assert untagged_client.demo is False
    assert len(await untagged_client.list_nodes()) == 3
