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

    @property
    def bandwidth_bps(self) -> int:
        return self.up_bps + self.down_bps


@dataclass
class Snapshot:
    devices: list[Device]
    updated_at: datetime | None
    error: str | None  # category only
