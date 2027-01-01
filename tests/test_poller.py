import asyncio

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
    p = Poller(client, 5, clock=clock, sleep=sleep)
    await asyncio.wait_for(p.run(), 1)
    assert client.calls == 3
    assert sleeps == [3.0, 3.0]  # 5-2, then the 12s poll skips to the 15s boundary
