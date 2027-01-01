"""Rolling per-device rate statistics over a fixed window (Req 8)."""
from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass

from .models import Device

WINDOW_SECONDS = 60.0


@dataclass(frozen=True)
class Sample:
    at: float  # seconds, from a monotonic clock
    up_bps: int
    down_bps: int

    @property
    def bandwidth_bps(self) -> int:
        return self.up_bps + self.down_bps


@dataclass(frozen=True)
class MetricStats:
    min: int
    max: int
    avg: float  # time-weighted


@dataclass(frozen=True)
class RateStats:
    sample_count: int
    up: MetricStats
    down: MetricStats
    bandwidth: MetricStats


def _metric(samples: list[Sample], value, max_gap: float) -> MetricStats:
    values = [value(s) for s in samples]
    # Each sample after the first is weighted by the time since the previous
    # sample. A gap longer than max_gap is excluded, not treated as zero.
    total = 0.0
    weighted = 0.0
    for prev, cur, v in zip(samples, samples[1:], values[1:]):
        gap = cur.at - prev.at
        if 0 < gap <= max_gap:
            total += gap
            weighted += v * gap
    avg = weighted / total if total > 0 else sum(values) / len(values)
    return MetricStats(min=min(values), max=max(values), avg=avg)


class StatsStore:
    def __init__(self, poll_interval: float, window: float = WINDOW_SECONDS) -> None:
        self._max_gap = 2 * poll_interval
        self._window = window
        self._samples: dict[str, deque[Sample]] = {}

    def record(self, devices: Iterable[Device], now: float) -> None:
        """Record one Sample per reported Device. Absent devices get none."""
        for d in devices:
            self._samples.setdefault(d.mac, deque()).append(Sample(now, d.up_bps, d.down_bps))
        self._prune(now)

    def stats_for(self, mac: str, now: float) -> RateStats | None:
        self._prune(now)
        samples = list(self._samples.get(mac, ()))
        if not samples:
            return None
        return RateStats(
            sample_count=len(samples),
            up=_metric(samples, lambda s: s.up_bps, self._max_gap),
            down=_metric(samples, lambda s: s.down_bps, self._max_gap),
            bandwidth=_metric(samples, lambda s: s.bandwidth_bps, self._max_gap),
        )

    def tracked_macs(self) -> set[str]:
        return set(self._samples)

    def _prune(self, now: float) -> None:
        cutoff = now - self._window
        for mac in list(self._samples):
            q = self._samples[mac]
            while q and q[0].at < cutoff:
                q.popleft()
            if not q:
                del self._samples[mac]
