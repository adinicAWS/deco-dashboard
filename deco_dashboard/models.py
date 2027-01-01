"""Domain model."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime


def normalize_mac(raw: str) -> str:
    """Return the MAC upper-case and dash-separated, e.g. AA-BB-CC-DD-EE-01.

    Input that is not 12 hex digits (after removing separators) is returned
    upper-cased and unchanged.
    """
    digits = re.sub(r"[^0-9A-Fa-f]", "", raw)
    if len(digits) != 12:
        return raw.upper()
    digits = digits.upper()
    return "-".join(digits[i : i + 2] for i in range(0, 12, 2))


@dataclass(frozen=True)
class Device:
    name: str
    mac: str  # normalized upper-case, dash-separated
    up_bps: int  # bytes per second
    down_bps: int
    connection: str | None = None  # "wired", "wifi_2_4", "wifi_5", or None
    node: str | None = None  # Deco unit nickname; filled in when the API response is built

    @property
    def bandwidth_bps(self) -> int:
        return self.up_bps + self.down_bps


@dataclass(frozen=True)
class Node:
    """One Deco unit. `mac` is kept exactly as the Deco reports it, because the
    Deco expects that form when asked for the unit's clients."""

    name: str
    mac: str


@dataclass
class Snapshot:
    devices: list[Device]
    updated_at: datetime | None
    error: str | None  # category only
