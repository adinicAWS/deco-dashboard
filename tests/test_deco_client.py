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
