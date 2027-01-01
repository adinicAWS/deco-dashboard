"""Fill a usage database with made-up history, so the charts can be tried without waiting days.

    python -m mock_deco.seed_usage [DATA_DIR] [DAYS]

Writes DATA_DIR/usage.db (default ./data and 30 days). The devices and MACs match the mock Deco.
"""
from __future__ import annotations

import math
import random
import sys
import time
from pathlib import Path

from deco_dashboard.usage import HOUR, NETWORK, Bucket, UsageStore, UsageTracker

from .server import DEVICE_NAMES

# Typical busy rate per device in bytes per second, like the mock's kbit/s figures.
TYPICAL = [2, 30, 400, 4_000, 20_000]


def seed(data_dir: Path, days: int = 30, now: float | None = None, seed_value: int = 1) -> int:
    rng = random.Random(seed_value)
    now = time.time() if now is None else now
    end = int(now // HOUR * HOUR)
    tracker = UsageTracker(5)
    store = UsageStore(Path(data_dir) / "usage.db", tracker)
    if not store.open():
        raise SystemExit("Could not open the usage database")
    macs = [f"AA-BB-CC-00-00-{i:02X}" for i in range(len(DEVICE_NAMES))]
    typical = [rng.choice(TYPICAL) * 125 for _ in macs]  # kbit/s figure to bytes per second
    rows = 0
    for h in range(end - days * 24 * HOUR, end, HOUR):
        hour_of_day = (h // HOUR) % 24
        evening = 0.3 + 0.7 * math.exp(-((hour_of_day - 20) ** 2) / 18)  # busiest around 8pm
        net = Bucket()
        for mac, base in zip(macs, typical):
            if rng.random() < 0.25:
                continue  # not active this hour
            scale = evening * rng.uniform(0.05, 1.6)
            down = base * scale
            up = down * rng.uniform(0.02, 0.3)
            b = Bucket()
            for rate in (0.3, 1.0, 0.6, 1.4):  # four samples make a min, a max and an average
                b.add(up * rate, down * rate, HOUR / 4)
            tracker.buckets[(h, mac)] = b
            net.up_bytes += b.up_bytes
            net.down_bytes += b.down_bytes
            net.seconds = HOUR
            for attr in ("up_min", "up_max", "down_min", "down_max", "total_min", "total_max"):
                setattr(net, attr, (getattr(net, attr) or 0) + getattr(b, attr))
            rows += 1
        if net.seconds:
            tracker.buckets[(h, NETWORK)] = net
        if len(tracker.buckets) > 5000:
            store.flush()
    for mac, name in zip(macs, DEVICE_NAMES):
        tracker.names[mac] = (name, end)
    store.flush()
    store.close()
    return rows


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data")
    n = seed(folder, int(sys.argv[2]) if len(sys.argv) > 2 else 30)
    print(f"Wrote {n} device-hours to {folder / 'usage.db'}")
