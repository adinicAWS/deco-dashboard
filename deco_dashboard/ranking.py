"""Pure ranking function (Req 1.1, 1.2, 1.4, 1.5, 1.6)."""
from __future__ import annotations

from collections.abc import Callable, Iterable

from .models import Device


def top_devices(
    devices: Iterable[Device],
    n: int = 10,
    *,
    score: Callable[[Device], float] | None = None,
) -> list[Device]:
    """Return up to n Devices by score descending, ties by MAC ascending.

    The score defaults to the Device's current Bandwidth.
    """
    if n <= 0:
        return []
    score = score or (lambda d: d.bandwidth_bps)
    return sorted(devices, key=lambda d: (-score(d), d.mac))[:n]
