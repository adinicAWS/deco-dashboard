"""Fill a usage database with made-up history for the last 24 hours, so the chart can be tried
without waiting a day.

    python -m mock_deco.seed_usage [DATA_DIR]

Writes DATA_DIR/usage.db (default ./data) with one row per device per minute. The devices and
MACs match the mock Deco.
"""
from __future__ import annotations

import random
import sys
import time
from pathlib import Path

from deco_dashboard.usage import MINUTE, NETWORK, WINDOW_MINUTES, Bucket, UsageStore, UsageTracker

from .server import DEVICE_NAMES

# Typical busy rate per device in kbit/s, like the mock's figures, as bytes per second.
TYPICAL = [2, 30, 400, 4_000, 20_000]
SAMPLE_SECONDS = 15  # four samples a minute stand in for the real 5-second polls


def seed(data_dir: Path, now: float | None = None, seed_value: int = 1) -> int:
    rng = random.Random(seed_value)
    now = time.time() if now is None else now
    end = int(now // MINUTE * MINUTE)
    tracker = UsageTracker(5)
    store = UsageStore(Path(data_dir) / "usage.db", tracker)
    if not store.open():
        raise SystemExit("Could not open the usage database")
    macs = [f"AA-BB-CC-00-00-{i:02X}" for i in range(len(DEVICE_NAMES))]
    typical = [rng.choice(TYPICAL) * 125 for _ in macs]
    busy = [rng.random() < 0.4 for _ in macs]  # each device switches between busy and quiet spells
    rows = 0
    for m in range(end - (WINDOW_MINUTES - 1) * MINUTE, end + MINUTE, MINUTE):
        net = Bucket()
        sample_up = [0.0] * 4
        sample_down = [0.0] * 4
        sample_up_bytes = [0.0] * 4
        sample_down_bytes = [0.0] * 4
        for i, (mac, base) in enumerate(zip(macs, typical)):
            if rng.random() < (0.04 if busy[i] else 0.02):
                busy[i] = not busy[i]
            if not busy[i]:
                continue
            down = base * rng.uniform(0.1, 1.5)
            up = down * rng.uniform(0.02, 0.3)
            b = Bucket()
            for j in range(4):
                r = rng.uniform(0.3, 1.4)
                b.add(up * r, down * r, SAMPLE_SECONDS)
                sample_up[j] += up * r
                sample_down[j] += down * r
                sample_up_bytes[j] += up * r * SAMPLE_SECONDS
                sample_down_bytes[j] += down * r * SAMPLE_SECONDS
            tracker.buckets[(m, mac)] = b
            rows += 1
        if any(sample_down) or any(sample_up):
            for j in range(4):  # the network row sums the devices at each sample
                net.add(sample_up[j], sample_down[j], SAMPLE_SECONDS, sample_up_bytes[j], sample_down_bytes[j])
            tracker.buckets[(m, NETWORK)] = net
        if len(tracker.buckets) > 5000:
            store.flush(now)
    for mac, name in zip(macs, DEVICE_NAMES):
        tracker.names[mac] = (name, end)
    store.flush(now)
    store.close()
    return rows


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data")
    print(f"Wrote {seed(folder)} device-minutes to {folder / 'usage.db'}")
