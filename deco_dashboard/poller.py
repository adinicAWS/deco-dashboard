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

from .deco_client import AUTH_FAILED, BAD_RESPONSE, DecoClient, DecoError
from .models import Snapshot
from .stats import StatsStore

log = logging.getLogger(__name__)


class Poller:
    def __init__(
        self,
        client: DecoClient,
        interval: float,
        stats: StatsStore | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.interval = interval
        self.stats = stats or StatsStore(interval)
        self.snapshot = Snapshot(devices=[], updated_at=None, error=None)
        self.halted = False
        self._client = client
        self._clock = clock
        self._wall_clock = wall_clock
        self._sleep = sleep

    def now(self) -> float:
        """Current time on the clock used for Samples."""
        return self._clock()

    async def poll_once(self) -> None:
        try:
            devices = await self._client.list_clients()
        except DecoError as exc:
            self._fail(exc.category)
            return
        except Exception:
            log.exception("Unexpected error while polling the Deco")
            self._fail(BAD_RESPONSE)
            return
        self.stats.record(devices, self._clock())
        self.snapshot = Snapshot(devices=devices, updated_at=self._wall_clock(), error=None)

    def _fail(self, category: str) -> None:
        # Keep the previous devices and updated_at; record the category only.
        self.snapshot = Snapshot(
            devices=self.snapshot.devices, updated_at=self.snapshot.updated_at, error=category
        )
        if category == AUTH_FAILED:
            self.halted = True
            log.error("Deco rejected the credentials. Polling stopped until restart.")
        else:
            log.warning("Poll failed: %s", category)

    async def run(self) -> None:
        """Poll until cancelled or until the credentials are rejected."""
        while not self.halted:
            started = self._clock()
            await self.poll_once()
            if self.halted:
                return
            elapsed = self._clock() - started
            # Sleep to the next interval boundary, skipping any that passed.
            cycles = max(1, math.ceil(elapsed / self.interval))
            await self._sleep(cycles * self.interval - elapsed)
