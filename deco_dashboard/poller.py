"""Background poller (Req 2.5, 2.6, 8.1, 9.1-9.5).

Polls the Deco one at a time, records Samples on success, and keeps the last
good data on failure. After the Deco rejects the credentials it stops, because
each failed login uses one of the Deco's allowed attempts.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from .deco_client import AUTH_FAILED, BAD_RESPONSE, SESSION_EXPIRED_REASON, DecoClient, DecoError
from .models import Snapshot
from .stats import StatsStore
from .usage import UsageTracker

log = logging.getLogger(__name__)


class Poller:
    def __init__(
        self,
        client: DecoClient,
        interval: float,
        stats: StatsStore | None = None,
        *,
        node_refresh: float = 60.0,
        usage: UsageTracker | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.interval = interval
        self.stats = stats or StatsStore(interval)
        self.snapshot = Snapshot(devices=[], updated_at=None, error=None)
        self.halted = False
        self.usage = usage  # records hourly usage from each successful poll
        self.node_refresh = node_refresh  # seconds between Deco unit lookups; 0 turns them off
        self.node_map: dict[str, str] = {}  # device MAC -> Deco unit name
        self._next_node_refresh: float | None = None  # None: due now
        self._client = client
        self._clock = clock
        self._wall_clock = wall_clock
        self._sleep = sleep

    @property
    def demo(self) -> bool:
        """True when the client is talking to the mock Deco."""
        return getattr(self._client, "demo", False) is True

    def now(self) -> float:
        """Current time on the clock used for Samples."""
        return self._clock()

    async def poll_once(self) -> None:
        try:
            devices = await self._client.list_clients()
        except DecoError as exc:
            self._fail(exc.category, exc.reason)
            return
        except Exception:
            log.exception("Unexpected error while polling the Deco")
            self._fail(BAD_RESPONSE)
            return
        mono = self._clock()
        self.stats.record(devices, mono)
        if self.usage is not None:
            self.usage.record(devices, mono, self._wall_clock().timestamp())
        self.snapshot = Snapshot(devices=devices, updated_at=self._wall_clock(), error=None)

    def _fail(self, category: str, reason: str | None = None) -> None:
        # Keep the previous devices and updated_at; record the category only.
        self.snapshot = Snapshot(
            devices=self.snapshot.devices, updated_at=self.snapshot.updated_at, error=category
        )
        # A session that ended twice in a row is not a rejected password: keep polling.
        if category == AUTH_FAILED and reason != SESSION_EXPIRED_REASON:
            self.halted = True
            log.error("Deco rejected the credentials. Polling stopped until restart.")
        else:
            log.warning("Poll failed: %s", category)

    def _node_refresh_due(self) -> bool:
        if self.node_refresh <= 0:
            return False
        return self._next_node_refresh is None or self._clock() >= self._next_node_refresh

    async def refresh_nodes(self) -> None:
        """Rebuild the map of device MAC to Deco unit name.

        On failure the old map stays and the poll error state is left alone. The one
        exception is a rejected password, which stops polling as it does for a poll.
        """
        self._next_node_refresh = self._clock() + self.node_refresh
        try:
            mapping: dict[str, str] = {}
            for node in await self._client.list_nodes():
                for mac in await self._client.list_node_clients(node.mac):
                    mapping[mac] = node.name
        except DecoError as exc:
            if exc.category == AUTH_FAILED and exc.reason != SESSION_EXPIRED_REASON:
                self._fail(exc.category, exc.reason)
            else:
                log.warning("Deco unit lookup failed: %s", exc.category)
            return
        except Exception:
            log.exception("Unexpected error during the Deco unit lookup")
            return
        self.node_map = mapping

    async def run(self) -> None:
        """Poll until cancelled or until the credentials are rejected."""
        while not self.halted:
            started = self._clock()
            await self.poll_once()
            if not self.halted and self.snapshot.error is None and self._node_refresh_due():
                await self.refresh_nodes()
            if self.halted:
                return
            elapsed = self._clock() - started
            # Sleep to the next interval boundary, skipping any that passed.
            cycles = max(1, math.ceil(elapsed / self.interval))
            await self._sleep(cycles * self.interval - elapsed)
