"""Usage history for the last 24 hours, minute by minute (Req 16, 17).

The Deco reports only current rates, so usage is an estimate: rate times the time
since the previous poll. Counts build up in memory (UsageTracker) and are added to
per-minute rows in a SQLite file once a minute (UsageStore). Rows older than 26 hours
are deleted on every flush, so the database stays small and holds no long-term history.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import Device

log = logging.getLogger(__name__)

NETWORK = "*"  # reserved key for the whole-network bucket; never a valid MAC
MINUTE = 60
WINDOW_MINUTES = 1440  # the page shows the last 24 hours
KEEP_SECONDS = 26 * 3600  # rows older than this are deleted: 24 hours shown, plus a margin
MAX_PENDING_BUCKETS = 60_000  # about a day of unsaved counts; the limit while the database cannot be written


def _lo(a: float | None, b: float | None) -> float | None:
    return b if a is None else a if b is None else min(a, b)


def _hi(a: float | None, b: float | None) -> float | None:
    return b if a is None else a if b is None else max(a, b)


@dataclass
class Bucket:
    """Usage of one device (or the network) in one minute. Rates are bytes per second."""

    up_bytes: float = 0.0
    down_bytes: float = 0.0
    seconds: float = 0.0
    up_min: float | None = None
    up_max: float | None = None
    down_min: float | None = None
    down_max: float | None = None
    total_min: float | None = None
    total_max: float | None = None

    def add(self, up_rate: float, down_rate: float, seconds: float,
            up_bytes: float | None = None, down_bytes: float | None = None) -> None:
        """Count one interval. The bytes default to rate times time."""
        self.up_bytes += up_rate * seconds if up_bytes is None else up_bytes
        self.down_bytes += down_rate * seconds if down_bytes is None else down_bytes
        self.seconds += seconds
        total = up_rate + down_rate
        self.up_min, self.up_max = _lo(self.up_min, up_rate), _hi(self.up_max, up_rate)
        self.down_min, self.down_max = _lo(self.down_min, down_rate), _hi(self.down_max, down_rate)
        self.total_min, self.total_max = _lo(self.total_min, total), _hi(self.total_max, total)

    def merge(self, other: "Bucket") -> None:
        self.up_bytes += other.up_bytes
        self.down_bytes += other.down_bytes
        self.seconds += other.seconds
        self.up_min, self.up_max = _lo(self.up_min, other.up_min), _hi(self.up_max, other.up_max)
        self.down_min, self.down_max = _lo(self.down_min, other.down_min), _hi(self.down_max, other.down_max)
        self.total_min, self.total_max = _lo(self.total_min, other.total_min), _hi(self.total_max, other.total_max)


class UsageTracker:
    """Turns each poll into per-minute buckets held in memory until they are flushed."""

    def __init__(self, poll_interval: float) -> None:
        self.lock = threading.RLock()  # shared with UsageStore so reads and flushes are consistent
        self._max_gap = 2 * poll_interval
        self._last: dict[str, float] = {}  # mac -> monotonic time of its previous sample
        self._last_net: float | None = None
        self.buckets: dict[tuple[int, str], Bucket] = {}  # (minute, mac or NETWORK) -> not yet saved
        self.names: dict[str, tuple[str, int]] = {}  # mac -> (name, last seen, Unix seconds)

    def record(self, devices: Iterable[Device], mono: float, wall: float) -> None:
        """One successful poll at monotonic time `mono` and Unix time `wall`."""
        minute = int(wall // MINUTE * MINUTE)
        net_up = net_down = 0
        net_up_bytes = net_down_bytes = 0.0
        with self.lock:
            for d in devices:
                prev = self._last.get(d.mac)
                self._last[d.mac] = mono
                net_up += d.up_bps
                net_down += d.down_bps
                self.names[d.mac] = (d.name, int(wall))
                if prev is None:
                    continue
                dt = mono - prev
                if dt <= 0 or dt > self._max_gap:
                    continue  # a gap (outage, restart, missed polls): count nothing
                self.buckets.setdefault((minute, d.mac), Bucket()).add(d.up_bps, d.down_bps, dt)
                net_up_bytes += d.up_bps * dt
                net_down_bytes += d.down_bps * dt
            prev_net, self._last_net = self._last_net, mono
            if prev_net is not None and 0 < mono - prev_net <= self._max_gap:
                # Network rates are the sum over all devices at this poll. Its bytes are the
                # sum of the devices' bytes, so the network row matches the device table.
                self.buckets.setdefault((minute, NETWORK), Bucket()).add(
                    net_up, net_down, mono - prev_net, net_up_bytes, net_down_bytes
                )
            # Forget devices not seen for an hour, so this map cannot grow without end.
            self._last = {m: t for m, t in self._last.items() if mono - t <= 3600}
            self._enforce_limit()

    def clear(self) -> None:
        with self.lock:
            self.buckets.clear()
            self.names.clear()

    def _enforce_limit(self) -> None:
        while len(self.buckets) > MAX_PENDING_BUCKETS:
            oldest = min(m for m, _ in self.buckets)
            for key in [k for k in self.buckets if k[0] == oldest]:
                del self.buckets[key]


_UPSERT = """
INSERT INTO usage_minute (minute, mac, up_bytes, down_bytes, seconds,
                          up_min, up_max, down_min, down_max, total_min, total_max)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (minute, mac) DO UPDATE SET
  up_bytes = up_bytes + excluded.up_bytes,
  down_bytes = down_bytes + excluded.down_bytes,
  seconds = seconds + excluded.seconds,
  up_min = MIN(up_min, excluded.up_min), up_max = MAX(up_max, excluded.up_max),
  down_min = MIN(down_min, excluded.down_min), down_max = MAX(down_max, excluded.down_max),
  total_min = MIN(total_min, excluded.total_min), total_max = MAX(total_max, excluded.total_max)
"""
_SCHEMA = """
CREATE TABLE IF NOT EXISTS usage_minute (
  minute INTEGER NOT NULL, mac TEXT NOT NULL,
  up_bytes INTEGER NOT NULL, down_bytes INTEGER NOT NULL, seconds REAL NOT NULL,
  up_min INTEGER NOT NULL, up_max INTEGER NOT NULL,
  down_min INTEGER NOT NULL, down_max INTEGER NOT NULL,
  total_min INTEGER NOT NULL, total_max INTEGER NOT NULL,
  PRIMARY KEY (minute, mac)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS devices (mac TEXT PRIMARY KEY, name TEXT NOT NULL, last_seen INTEGER NOT NULL);
"""
_COLUMNS = "up_bytes, down_bytes, seconds, up_min, up_max, down_min, down_max, total_min, total_max"


class UsageStore:
    """The SQLite file. All calls take the tracker's lock, so they are safe from worker threads."""

    def __init__(self, path: Path, tracker: UsageTracker) -> None:
        self.path = Path(path)
        self.tracker = tracker
        self.available = False  # True while the database can be read and written
        self._conn: sqlite3.Connection | None = None

    # -- connection --
    def open(self) -> bool:
        with self.tracker.lock:
            return self._connect()

    def close(self) -> None:
        with self.tracker.lock:
            self._reset()

    def _connect(self) -> bool:
        if self._conn is not None:
            return True
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(_SCHEMA)
            # An earlier version kept hourly rows in a table called usage. They are not used now.
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'usage'").fetchone():
                conn.execute("DROP TABLE usage")
                log.info("Usage history: removed the old hourly usage table")
            conn.commit()
        except (sqlite3.Error, OSError) as exc:
            self._fail("open", exc)
            return False
        self._conn = conn
        self.available = True
        return True

    def _reset(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
        self._conn = None

    def _fail(self, what: str, exc: Exception) -> None:
        if self.available or self._conn is not None:
            log.warning("Usage history: %s failed (%s: %s)", what, type(exc).__name__, exc)
        self.available = False
        self._reset()

    # -- writing --
    def flush(self, now: float | None = None) -> bool:
        """Add the pending counts to the database and delete rows older than 26 hours.

        Returns whether the database is available."""
        now = time.time() if now is None else now
        cutoff = int(now // MINUTE * MINUTE) - KEEP_SECONDS
        with self.tracker.lock:
            if not self._connect():
                return False
            t = self.tracker
            rows = [
                (m, mac, round(b.up_bytes), round(b.down_bytes), b.seconds,
                 round(b.up_min), round(b.up_max), round(b.down_min), round(b.down_max),
                 round(b.total_min), round(b.total_max))
                for (m, mac), b in t.buckets.items()
            ]
            names = [(mac, name, seen) for mac, (name, seen) in t.names.items()]
            try:
                with self._conn:  # one transaction
                    self._conn.executemany(_UPSERT, rows)
                    self._conn.executemany(
                        "INSERT INTO devices (mac, name, last_seen) VALUES (?, ?, ?) "
                        "ON CONFLICT (mac) DO UPDATE SET name = excluded.name, last_seen = excluded.last_seen",
                        names,
                    )
                    self._conn.execute("DELETE FROM usage_minute WHERE minute < ?", (cutoff,))
                    self._conn.execute("DELETE FROM devices WHERE last_seen < ?", (cutoff,))
            except sqlite3.Error as exc:
                self._fail("write", exc)  # the counts stay in memory and are retried next time
                return False
            t.clear()
            self.available = True
            return True

    # -- reading (database rows plus counts not yet flushed) --
    def _window(self, now: float) -> tuple[int, int]:
        end = int(now // MINUTE * MINUTE)
        return end - (WINDOW_MINUTES - 1) * MINUTE, end

    def series(self, mac: str | None, now: float) -> list[dict[str, Any]]:
        """One point per minute for the last 24 hours, oldest first. `mac` None means the whole network."""
        key = NETWORK if mac is None else mac
        start, end = self._window(now)
        merged: dict[int, Bucket] = {}
        with self.tracker.lock:
            if self._conn is not None:
                try:
                    rows = self._conn.execute(
                        f"SELECT minute, {_COLUMNS} FROM usage_minute WHERE mac = ? AND minute BETWEEN ? AND ?",
                        (key, start, end),
                    ).fetchall()
                except sqlite3.Error as exc:
                    self._fail("read", exc)
                    rows = []
                for row in rows:
                    merged.setdefault(row[0], Bucket()).merge(Bucket(*row[1:]))
            for (m, k), b in self.tracker.buckets.items():
                if k == key and start <= m <= end:
                    merged.setdefault(m, Bucket()).merge(replace(b))
        return [point(m, merged.get(m)) for m in range(start, end + MINUTE, MINUTE)]

    def devices(self, now: float) -> dict[str, Any]:
        """Usage totals for the last 24 hours per device (ranked) and for the whole network."""
        start, end = self._window(now)
        totals: dict[str, list[float]] = {}  # mac -> [up, down, seconds]
        names: dict[str, str] = {}
        with self.tracker.lock:
            if self._conn is not None:
                try:
                    for mac, up, down, secs in self._conn.execute(
                        "SELECT mac, SUM(up_bytes), SUM(down_bytes), SUM(seconds) FROM usage_minute "
                        "WHERE minute BETWEEN ? AND ? GROUP BY mac", (start, end)):
                        totals[mac] = [up, down, secs]
                    names.update(self._conn.execute("SELECT mac, name FROM devices").fetchall())
                except sqlite3.Error as exc:
                    self._fail("read", exc)
            for (m, mac), b in self.tracker.buckets.items():
                if start <= m <= end:
                    t = totals.setdefault(mac, [0, 0, 0])
                    t[0] += b.up_bytes
                    t[1] += b.down_bytes
                    t[2] += b.seconds
            names.update({mac: name for mac, (name, _) in self.tracker.names.items()})
        net = totals.pop(NETWORK, [0, 0, 0])
        devices = [
            {"name": names.get(mac, mac), "mac": mac, "up_bytes": round(t[0]), "down_bytes": round(t[1])}
            for mac, t in totals.items() if t[2] > 0
        ]
        devices.sort(key=lambda d: (-(d["up_bytes"] + d["down_bytes"]), d["mac"]))
        return {"network": {"up_bytes": round(net[0]), "down_bytes": round(net[1])}, "devices": devices}


def _rates(up: float | None, down: float | None, total: float | None) -> dict[str, int]:
    return {"up_bps": round(up or 0), "down_bps": round(down or 0), "total_bps": round(total or 0)}


def point(minute: int, b: Bucket | None) -> dict[str, Any]:
    """The API form of one minute. Minutes with nothing counted have no rates."""
    stamp = datetime.fromtimestamp(minute, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if b is None or b.seconds <= 0:
        return {"minute": stamp, "up_bytes": 0, "down_bytes": 0, "seconds": 0, "avg": None, "min": None, "max": None}
    up_avg, down_avg = b.up_bytes / b.seconds, b.down_bytes / b.seconds

    def clamp(value: float, low: float | None, high: float | None) -> float:
        # Bytes are rounded to whole numbers, so keep the average inside the observed range.
        return min(max(value, low if low is not None else value), high if high is not None else value)

    up_avg = clamp(up_avg, b.up_min, b.up_max)
    down_avg = clamp(down_avg, b.down_min, b.down_max)
    total_avg = clamp((b.up_bytes + b.down_bytes) / b.seconds, b.total_min, b.total_max)
    return {
        "minute": stamp,
        "up_bytes": round(b.up_bytes),
        "down_bytes": round(b.down_bytes),
        "seconds": round(b.seconds),
        "avg": _rates(up_avg, down_avg, total_avg),
        "min": _rates(b.up_min, b.down_min, b.total_min),
        "max": _rates(b.up_max, b.down_max, b.total_max),
    }
