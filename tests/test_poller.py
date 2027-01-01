import asyncio

import pytest

from deco_dashboard.deco_client import AUTH_FAILED, UNREACHABLE, DecoError
from deco_dashboard.models import Device
from deco_dashboard.poller import Poller


def dev(mac="AA-BB-CC-DD-EE-01", down=100):
    return Device(name="x", mac=mac, up_bps=0, down_bps=down)


class FakeClient:
    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    async def list_clients(self):
        self.calls += 1
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


async def test_success_stores_snapshot_and_sample():
    clock = Clock()
    p = Poller(FakeClient([[dev()]]), 5, clock=clock)
    await p.poll_once()
    assert p.snapshot.devices == [dev()]
    assert p.snapshot.error is None and p.snapshot.updated_at is not None
    assert p.stats.stats_for("AA-BB-CC-DD-EE-01", 0.0).sample_count == 1


async def test_failure_keeps_data_and_adds_no_sample():
    clock = Clock()
    p = Poller(FakeClient([[dev()], DecoError(UNREACHABLE, "ReadTimeout")]), 5, clock=clock)
    await p.poll_once()
    updated = p.snapshot.updated_at
    clock.t = 5.0
    await p.poll_once()
    assert p.snapshot.devices == [dev()]
    assert p.snapshot.updated_at == updated
    assert p.snapshot.error == UNREACHABLE
    assert p.stats.stats_for("AA-BB-CC-DD-EE-01", 5.0).sample_count == 1
    assert not p.halted


async def test_unexpected_error_does_not_crash():
    p = Poller(FakeClient([RuntimeError("boom")]), 5)
    await p.poll_once()
    assert p.snapshot.error == "bad_response"
    assert not p.halted


async def test_stops_after_auth_failed():
    client = FakeClient([DecoError(AUTH_FAILED)])
    sleeps = []

    async def sleep(s):
        sleeps.append(s)

    p = Poller(client, 5, sleep=sleep)
    await asyncio.wait_for(p.run(), 1)
    assert client.calls == 1
    assert p.halted and p.snapshot.error == AUTH_FAILED
    assert sleeps == []


async def test_sleeps_to_next_boundary_and_skips_missed_cycles():
    clock = Clock()
    sleeps = []

    class SlowClient:
        calls = 0

        async def list_clients(self):
            self.calls += 1
            if self.calls == 3:
                raise DecoError(AUTH_FAILED)
            clock.t += (2.0, 12.0)[self.calls - 1]  # a fast poll, then one that takes 12s
            return [dev()]

    async def sleep(s):
        sleeps.append(s)
        clock.t += s

    client = SlowClient()
    p = Poller(client, 5, clock=clock, sleep=sleep, node_refresh=0)
    await asyncio.wait_for(p.run(), 1)
    assert client.calls == 3
    assert sleeps == [3.0, 3.0]  # 5-2, then the 12s poll skips to the 15s boundary


# ---- Deco unit lookup (Req 12) ----
from deco_dashboard.deco_client import SESSION_EXPIRED_REASON  # noqa: E402
from deco_dashboard.models import Node  # noqa: E402


class Stop(Exception):
    pass


class UnitClient:
    """Fake client: the same devices every poll, a fixed unit list, scripted unit errors."""

    def __init__(self, poll_error=None, unit_errors=()):
        self.poll_error = poll_error
        self.unit_errors = list(unit_errors)  # one entry per list_nodes call: None or an exception
        self.list_nodes_calls = 0

    async def list_clients(self):
        if self.poll_error:
            raise self.poll_error
        return [dev()]

    async def list_nodes(self):
        self.list_nodes_calls += 1
        err = self.unit_errors.pop(0) if self.unit_errors else None
        if err:
            raise err
        return [Node("Kitchen", "11-22"), Node("Bedroom", "11-23")]

    async def list_node_clients(self, mac):
        return {"AA-BB-CC-DD-EE-01"} if mac == "11-22" else set()


async def run_polls(poller, clock, polls):
    """Run the loop for `polls` polls, advancing the fake clock by each sleep."""
    slept = 0

    async def sleep(s):
        nonlocal slept
        slept += 1
        clock.t += s
        if slept >= polls:
            raise Stop

    poller._sleep = sleep
    with pytest.raises(Stop):
        await poller.run()


async def test_unit_map_built_on_first_poll():
    clock = Clock()
    p = Poller(UnitClient(), 5, clock=clock)
    await run_polls(p, clock, 1)
    assert p.node_map == {"AA-BB-CC-DD-EE-01": "Kitchen"}


async def test_unit_lookup_runs_on_its_interval_not_every_poll():
    clock = Clock()
    client = UnitClient()
    p = Poller(client, 5, clock=clock, node_refresh=60)
    await run_polls(p, clock, 13)  # polls at t = 0, 5, ..., 60
    assert client.list_nodes_calls == 2


async def test_unit_lookup_can_be_turned_off():
    clock = Clock()
    client = UnitClient()
    p = Poller(client, 5, clock=clock, node_refresh=0)
    await run_polls(p, clock, 5)
    assert client.list_nodes_calls == 0 and p.node_map == {}


async def test_failed_lookup_keeps_old_map_and_poll_state():
    clock = Clock()
    client = UnitClient(unit_errors=[None, DecoError(UNREACHABLE, "ReadTimeout")])
    p = Poller(client, 5, clock=clock, node_refresh=60)
    await run_polls(p, clock, 13)
    assert client.list_nodes_calls == 2
    assert p.node_map == {"AA-BB-CC-DD-EE-01": "Kitchen"}
    assert p.snapshot.error is None and not p.halted


async def test_rejected_password_during_lookup_stops_polling():
    clock = Clock()
    p = Poller(UnitClient(unit_errors=[DecoError(AUTH_FAILED)]), 5, clock=clock)
    await asyncio.wait_for(p.run(), 1)
    assert p.halted and p.snapshot.error == AUTH_FAILED


async def test_lookup_is_skipped_when_the_poll_fails():
    clock = Clock()
    client = UnitClient(poll_error=DecoError(UNREACHABLE))
    p = Poller(client, 5, clock=clock)
    await run_polls(p, clock, 3)
    assert client.list_nodes_calls == 0


async def test_session_that_ends_twice_does_not_stop_polling():
    clock = Clock()
    p = Poller(UnitClient(poll_error=DecoError(AUTH_FAILED, SESSION_EXPIRED_REASON)), 5, clock=clock)
    await run_polls(p, clock, 3)
    assert not p.halted and p.snapshot.error == AUTH_FAILED
