# Design Document

## Overview

Deco Dashboard is a single Python process (FastAPI, run by uvicorn) that polls a TP-Link Deco mesh in the background, caches the client list, and serves a JSON API plus a static HTML/JS page. It runs in a Docker container on a Raspberry Pi (Raspbian 12 bookworm, 32-bit armv7l, Python 3.11 on the host). A Debian-based devcontainer, with a mock Deco server, supports development and testing with no real hardware.

Key decisions:

- **Python and FastAPI.** Small footprint on a Pi, and good library support. The frontend is plain HTML and JavaScript with no build step.
- **Background poller with a cache.** Page loads never hit the Deco directly, so the Deco sees one request per poll interval regardless of how many browsers are open (2.5, 2.6).
- **Deco local API.** TP-Link publishes no official API. The Deco_Client uses the local web API of the main Deco unit (RSA/AES-encrypted login, then a client-list call returning per-client `up_speed` and `down_speed`). The protocol is isolated behind a `DecoClient` interface, so it can be swapped or fixed without touching the rest. During implementation, the exact protocol will be checked against an open-source reference implementation and the mock will mirror it.
- **Rolling 60-second stats in memory.** A `StatsStore` keeps recent Samples per MAC and computes min, max and time-weighted average on demand. At 5-second polls, 36 devices hold about 430 Samples, so memory is negligible on the Pi. The calculation is pure (Samples and a clock value in, stats out), so it is property-testable (8.x).
- **Sequential poll loop.** Each poll finishes before the next starts, and missed poll times are skipped, so slow Deco responses never pile up requests (9.1).
- **Stop on rejected credentials.** After `auth_failed` the poller stops logging in until restart, because each failed login uses one of the Deco's allowed attempts (9.3).
- **Pure ranking function.** Ranking has no I/O and is the main target for property-based tests.
- **Usage history in SQLite.** The Deco reports only current rates, so the Backend estimates Usage as rate times the time between polls, adding to hourly Usage_Buckets. The smallest unit the page shows is one hour, so only hourly totals are stored, in one SQLite file (standard library `sqlite3`, no new dependency). Counts build up in memory and are added to the current hour's row about once a minute (and on shutdown), which keeps writes to the Pi's SD card low. Each row also holds the seconds counted and the lowest and highest rates of the hour. About 35 devices for a year is roughly 315,000 rows, about 20 MB (16.x, 17.x).
- **Same gap rule as the stats.** An interval longer than twice the polling interval counts no Usage, exactly as in the 60-second stats, so outages and restarts are gaps and not invented traffic (16.2, 16.10).
- **History never blocks polling.** Database calls run in a worker thread, and a failed write keeps the counts in memory, up to a limit, and retries at the next flush. Polling and rates carry on (16.9).
- **Minute buckets beside the hourly ones.** The tracker adds each counted interval to an hourly bucket and to a minute bucket with the same content (bytes, seconds counted, lowest and highest rates). A second table `usage_minute` holds the minutes. Polling stays at 5 seconds and nothing extra is written between flushes: each minute's point is built from the 12 polls in it. Minute rows older than 26 hours are deleted during each flush, so the table holds about 1,500 minutes for each device, roughly 60,000 rows and about 6 MB. Each flush writes about 75 rows (37 hourly, 37 minute, and names), which is small for the SD card (20.x).
- **Areas, not thousands of bars, for the minute chart.** 1,440 points as bars would need about 4,000 SVG elements. Above 300 points the chart draws one path for the download area, one for the upload area and one for the peak line. The hover and tap readout finds the point from the pointer position on one overlay rectangle, so it works for any number of points (21.x).
- **Charts are inline SVG.** The usage chart is plain SVG built by a small module with no library and no build step. The bars use the theme's CSS variables, so both themes work (18.7).
- **Two chart views, because bytes and rates have different units.** "Data used" shows stacked download and upload bytes per hour. "Speed" shows the average download and upload rates stacked as bars, with a marker at the highest total rate of the hour. The minimum appears only in the tooltip, as it is usually zero (18.3, 18.4).
- **Two separate pages, one API.** `/compact` is a small page in old-style JavaScript, for the embedded Pi dashboard. `/` is the page for browsers and can use modern JavaScript and CSS. They read the same API response, and the small `format.js` rate formatter is shared and written in old-style JavaScript so that both can load it. Neither page needs a build step (10.x).
- **One set of rows, two layouts.** The full page renders one `<tr>` per Device. Above 700 px the table shows as usual. At 700 px or less, CSS turns the table into cards with `display: grid`: the first line is rank, name, average and a toggle button, the second line is a summary cell (`↓ 2.10 Mbit/s  ↑ 0.10 Mbit/s · Wi-Fi 5 GHz · Kitchen`), and MAC, total, min and max appear below when the card is open. The summary cell is hidden in the wide layout, and the table header is hidden in the card layout. A single tap handler on the table body opens and closes cards, and the set of open MACs survives refreshes, because every refresh rebuilds the rows (14.x).
- **Theme by CSS `color-scheme`.** The full page's colours use `light-dark()`, so they follow the `color-scheme` property. Auto leaves it at `dark light`, which follows the system. Light and Dark set `data-theme` on the root element, and CSS rules for `[data-theme]` force `color-scheme: light` or `dark`. A small `theme.js`, loaded in the `<head>` before the stylesheet paints, reads the saved choice from `localStorage` and sets `data-theme` at once, so there is no flash. The button in `app.js` cycles Auto, Light, Dark and saves the choice. If `localStorage` throws, the choice only lasts for the visit (15.x).
- **The compact page is frozen.** It shows five columns and gets none of the new features. Its script avoids anything the Pi kiosk browser lacked (`fetch`, `replaceChildren`, `async`/`await`), so new work on the full page cannot break the Pi (10.5).
- **Demo data is detected, not configured.** The mock Deco adds `"mock": true` to the `result` of its replies. A real Deco never sends that field, so the client sets a `demo` flag when it sees it, and the API passes it on. The full page then shows a "Demo data" label (13.x).
- **Deco_Unit lookup is slow and separate.** The client list does not say which Deco_Unit a Device uses (`access_host` is `"1"` for every client). Checked against a three-unit mesh: asking for each unit's client list (`device_mac` set to that unit's MAC) splits the full list exactly, with no overlap. That costs one unit-list call plus one call per unit, so it runs every 60 seconds and not on every poll, and its result is cached (12.2, 12.3).
- **Failures of the lookup stay separate.** A failed Deco_Unit lookup keeps the old mapping and never changes the poll error state (12.5).
- **Session clash risk.** The Deco appears to allow one owner session at a time: a separate probe run had two session expiries while the dashboard was polling. Every extra read adds exposure, so the lookup reuses the session and re-authenticates at most once per read (12.4).
- **Secrets only from environment.** Loaded with pydantic-settings, with credentials typed as `SecretStr`.
- **Deployment.** Docker Compose on the Pi, using a `python:3.11-slim-bookworm` base image built for `linux/arm/v7`. The Compose file sets `restart: unless-stopped` so the container starts after a reboot, reads Config from `.env`, and publishes port 8088. That port is free on the Pi, which already uses 1883, 9000, 9001, 8080 and 8081 for other containers, and Home Assistant likely uses 8123. The port is configurable if it ever clashes. The image is built on the Pi with `docker compose build`.
- **32-bit ARM dependencies.** PyPI has no armv7 wheels for some packages with native code (for example `cryptography` and `pydantic-core`), and compiling them on a Pi is slow and can fail. The Dockerfile adds the piwheels index (`https://www.piwheels.org/simple`) as an extra pip index to get prebuilt armv7 wheels. Task 8.1 verifies the build on the Pi and falls back to a lighter dependency (for example `pycryptodome` or plain `os.environ` parsing) if a wheel is missing.
- **Python version.** Python 3.11 in both the devcontainer and the container image, so development matches production.

## Architecture

```mermaid
flowchart LR
  Browser -->|GET /, /api/top-devices| API[FastAPI app]
  API --> Cache[(In-memory snapshot)]
  Poller[Background poller] --> Cache
  Poller --> DC[DecoClient]
  DC -->|HTTP, local| Deco[Deco mesh main unit]
  Mock[Mock Deco server<br/>devcontainer only] -.-> DC
```

## Components and Interfaces

| Component | Responsibility | Requirements |
|---|---|---|
| `config.py` (`Settings`) | Load env vars: `DATA_DIR` (default `/data`), `USAGE_RETENTION_DAYS` (default 365, 0 turns usage recording off), `DECO_HOST`, `DECO_USERNAME`, `DECO_PASSWORD`, `POLL_INTERVAL_SECONDS` (default 5), `NODE_REFRESH_SECONDS` (default 60, 0 disables), `BIND_HOST` (default `0.0.0.0`), `PORT` (default 8088). Fail fast on missing values. | 2.5, 4.1, 4.4, 5.5 |
| `deco_client.py` (`DecoClient`) | `login()`, `list_clients() -> list[Device]`. Re-login and retry once on session expiry. Raises `DecoError` with a category (`unreachable`, `auth_failed`, `bad_response`). | 2.1-2.4 |
| `ranking.py` | `top_devices(devices, n=10, *, score=None) -> list[Device]`. Sort by the score descending, then MAC ascending. The score defaults to current Bandwidth. `app.py` passes the 60-second average Bandwidth, or the current Bandwidth when a Device has no Samples. | 1.1-1.5 |
| `stats.py` (`StatsStore`) | `record(devices, now)`, `stats_for(mac, now) -> RateStats`. Keeps Samples for the last 60 seconds per MAC, prunes old Samples and idle devices, computes min, max and time-weighted average, excluding gaps longer than twice the poll interval. | 8.1-8.6, 8.9 |
| `poller.py` | Sequential async loop: poll, record Samples on success, sleep until the next interval, skip missed cycles. Stores a `Snapshot` (devices, timestamp, last error, last success time). On failure it keeps the previous data and Samples. After `auth_failed` it stops polling. | 2.5, 2.6, 9.1, 9.3-9.5 |
| `app.py` | Routes: `GET /api/top-devices` (devices with Rate_Stats), `GET /health`, `GET /compact` (the compact page), static files at `/`. Errors map to 502/503 JSON with category only. | 1.x, 2.4, 5.6, 8.7, 8.8 |
| `deco_client.py` additions | `list_nodes() -> list[Node]` (unit nickname and MAC), `list_node_clients(node_mac) -> set[str]` (MACs attached to that unit). `list_clients()` also parses Connection and skips Devices reported not online. All reads share one helper that re-authenticates once on session expiry. | 2.3, 11.3, 12.1, 12.2, 12.4 |
| `poller.py` additions | A node refresher that runs every `NODE_REFRESH_SECONDS` (default 60, 0 disables), builds a MAC to nickname map, and keeps the last map on failure. It runs in the same sequential loop, so it never overlaps a poll. | 12.2-12.5 |
| `usage.py` (`UsageTracker`, `UsageStore`) | `UsageTracker.record(devices, mono_now, wall_now)` estimates bytes per Device and keeps pending counts in memory. `UsageStore` wraps SQLite: `flush(pending, names)` adds the counts with an upsert, `prune(older_than)` deletes old rows, `devices(range)` and `series(range, mac)` read rows and add the pending counts. Reads and writes run in a worker thread. | 16.x, 17.x |
| `app.py` additions | `GET /api/usage/devices`, `GET /api/usage/series`. A background task flushes every 60 seconds, prunes once a day, and flushes once more on shutdown. | 16.5, 16.7, 17.x |
| `static/` | Full page: `index.html`, `app.js` (an ES module using `fetch`), `style.css`, `theme.js` (loaded in the head), `usage.js` (the Usage section: range, device choice, SVG chart, table). Compact page: `compact.html`, `compact.js`, `compact.css` (old-style JavaScript with `XMLHttpRequest`). Shared: `format.js` (rate, connection, card summary and data-size formatting, old-style JavaScript). Fetches the API on the reported interval, formats rates, shows errors and last-update time. The full page also shows Rate_Stats, Network_Totals, Connection and Deco_Unit. | 3.1-3.5, 8.10, 10.x, 11.4, 12.6 |
| `logging_setup.py` | Log filter that redacts secret values. | 4.2 |
| `mock_deco/` | Small server that mimics the Deco endpoints with randomized rates. | 6.5, 7.1 |
| `.devcontainer/` | `devcontainer.json`, `postCreateCommand` for dependency install, forwarded port. | 6.x |
| `Dockerfile`, `compose.yaml` | arm/v7 image with piwheels, non-root user, `restart: unless-stopped`, `env_file: .env`, published port. | 5.1, 5.2, 5.4, 5.5 |
| `README.md` | Install and start steps for the Pi. | 5.3 |

API response for `GET /api/top-devices`:

```json
{
  "updated_at": "2026-12-31T10:00:00Z",
  "poll_interval_seconds": 5,
  "stats_window_seconds": 60,
  "demo": true,
  "totals": {"device_count": 34, "up_bps": 90000, "down_bps": 2400000, "bandwidth_bps": 2490000},
  "devices": [
    {"name": "Laptop", "mac": "AA-BB-CC-DD-EE-01",
     "up_bps": 12000, "down_bps": 880000, "bandwidth_bps": 892000,
     "connection": "wifi_5", "node": "Kitchen",
     "stats": {
       "sample_count": 12,
       "up_bps": {"min": 0, "max": 40000, "avg": 15000},
       "down_bps": {"min": 500000, "max": 1200000, "avg": 850000},
       "bandwidth_bps": {"min": 500000, "max": 1240000, "avg": 865000}
     }}
  ]
}
```

`demo` appears only when the backend is talking to the mock Deco.

Error response: `{"error": "unreachable" | "auth_failed" | "bad_response"}` with no other detail. If a cached snapshot exists, the endpoint still returns it with `error` and `updated_at` (the time of the last successful poll) alongside, so the page can keep showing the last list and show that it is stale (3.4, 9.4).

## Data Models

```python
@dataclass(frozen=True)
class Device:
    name: str
    mac: str          # normalized upper-case, dash-separated
    up_bps: int       # bytes per second
    down_bps: int
    connection: str | None = None   # "wired", "wifi_2_4", "wifi_5", or None
    node: str | None = None         # Deco_Unit nickname; set when the API response is built

    @property
    def bandwidth_bps(self) -> int:
        return self.up_bps + self.down_bps

@dataclass(frozen=True)
class Node:
    name: str         # decoded nickname
    mac: str

@dataclass(frozen=True)
class Sample:
    at: float         # monotonic seconds
    up_bps: int
    down_bps: int

@dataclass(frozen=True)
class MetricStats:
    min: int
    max: int
    avg: float        # time-weighted

@dataclass(frozen=True)
class RateStats:
    sample_count: int
    up: MetricStats
    down: MetricStats
    bandwidth: MetricStats

@dataclass
class Snapshot:
    devices: list[Device]
    updated_at: datetime | None   # last successful poll
    error: str | None   # category only
```

**Connection mapping.** The Deco's `connection_type` is `band2_4`, `band5` or `wired`. The Backend maps them to `wifi_2_4`, `wifi_5` and `wired`. A `wire_type` of `wired` also means `wired`. Any other or missing value gives `None`.

**Time-weighted average.** For Samples s1..sn in the window, each Sample s(i) (i > 1) is weighted by `t(i) - t(i-1)`. If `t(i) - t(i-1)` exceeds twice the polling interval, that interval gets weight 0 (the gap is excluded, not treated as zero). With one Sample, min, max and avg all equal that Sample. A Device with no Samples in the window has no stats.

### Usage schema and responses

```sql
CREATE TABLE usage (
  hour INTEGER NOT NULL,            -- Unix seconds, floored to the hour (UTC)
  mac TEXT NOT NULL,                -- device MAC, or '*' for the whole network
  up_bytes INTEGER NOT NULL, down_bytes INTEGER NOT NULL,
  seconds REAL NOT NULL,            -- time counted in this hour (gaps left out)
  up_min INTEGER NOT NULL, up_max INTEGER NOT NULL,          -- bytes per second
  down_min INTEGER NOT NULL, down_max INTEGER NOT NULL,
  total_min INTEGER NOT NULL, total_max INTEGER NOT NULL,
  PRIMARY KEY (hour, mac)) WITHOUT ROWID;
CREATE TABLE devices (mac TEXT PRIMARY KEY, name TEXT NOT NULL, last_seen INTEGER NOT NULL);
-- usage_minute has the same columns as usage, with `minute` (Unix seconds, floored to the minute) in place of `hour`.
```

The flush merges counts with `INSERT ... ON CONFLICT(hour, mac) DO UPDATE SET up_bytes = up_bytes + excluded.up_bytes, seconds = seconds + excluded.seconds, up_max = MAX(up_max, excluded.up_max), up_min = MIN(up_min, excluded.up_min), ...`, and the database uses WAL mode with `synchronous=NORMAL`. The whole network has its own row with `mac = '*'`. Its rates are the sum over all Devices at each poll, because the largest total of the network in an hour is not the sum of each Device's own largest rate. Its bytes are the sum of the Devices' bytes, so that it matches the table. A Sample counts towards an hour's minimum and maximum only when its interval was counted (so not the first Sample after a gap). The average of an hour is bytes divided by seconds counted, which matches the time-weighted averages of the 60-second stats. Bytes for an interval go to the hour of the poll that ends it, so an interval that crosses an hour boundary is off by at most one polling interval.

`GET /api/usage/devices?range=7d`:
```json
{"range": "7d", "estimate": true, "history_available": true,
 "network": {"up_bytes": 120000000, "down_bytes": 5400000000},
 "devices": [{"name": "TV", "mac": "AA-BB-CC-DD-EE-01", "up_bytes": 1000000, "down_bytes": 2100000000}]}
```
`GET /api/usage/series?range=24h&resolution=minute` gives 1,440 points with a `minute` key (same fields as below) in place of `hour`. `resolution` defaults to `hour`, and `minute` works only with `range=24h`.

`GET /api/usage/series?range=7d&mac=AA-BB-CC-DD-EE-01` (leave out `mac` for the network):
```json
{"range": "7d", "estimate": true, "history_available": true, "mac": "AA-BB-CC-DD-EE-01",
 "points": [{"hour": "2026-12-31T10:00:00Z", "up_bytes": 900000, "down_bytes": 52000000, "seconds": 3540,
             "avg": {"up_bps": 254, "down_bps": 14690, "total_bps": 14944},
             "min": {"up_bps": 0, "down_bps": 0, "total_bps": 0},
             "max": {"up_bps": 40000, "down_bps": 610000, "total_bps": 640000}},
            {"hour": "2026-12-31T11:00:00Z", "up_bytes": 0, "down_bytes": 0, "seconds": 0, "avg": null, "min": null, "max": null}]}
```

## Error Handling

- Deco unreachable, timeout: `DecoError(unreachable)`. The poller keeps the previous snapshot and records the error category. It retries on the next interval. The 20-second request timeout can exceed the interval, so the loop is sequential and skips missed cycles (9.1).
- Wrong credentials: `DecoError(auth_failed)`. The poller keeps the previous snapshot, reports the category, and stops polling until restart so it does not use up the Deco's login attempts (9.3).
- Usage_Store failure: the counts stay in memory (up to a fixed limit, the oldest dropped first) and the next flush retries. The Usage API reports `history_available: false` while the store is failing (16.9).
- Failed poll: no Samples are recorded, and existing Samples age out of the window normally (9.4, 9.5).
- Expired session: one automatic re-login and retry, then the error path above.
- Malformed response: `DecoError(bad_response)`.
- Missing configuration: startup exits with a message naming the setting, never printing values.
- Secrets: `SecretStr` plus the log redaction filter. Exception messages are built from category constants, not from upstream response bodies.
- Frontend: on a failed fetch, show the error banner and keep the last rendered table.

## Testing Strategy

- **Property-based tests** with Hypothesis (minimum 100 examples each) for ranking, serialization, secret redaction, config validation, rate statistics, and network totals.
- **Example-based tests** with pytest and `respx`/`httpx` mocking for `DecoClient` (login, list, re-login on expiry, error categories), both pages' scripts (run against a stub page with an embedded JavaScript engine, because Node is not installed in the devcontainer), the shared formatters, node-mapping refresh and failure handling, connection parsing, poller caching (call count), poller no-overlap and stop-on-`auth_failed`, session reuse across polls, health endpoint, config defaults, rate formatting, `.gitignore` entry, and presence of the Dockerfile and Compose file.
- **Smoke checks** for the devcontainer (container builds, `pytest` passes inside it, mock server starts, port forwarded) and a manual check on the Pi.
- Frontend rendering and refresh behavior (3.1, 3.2, 3.4, 3.5) are verified manually against the mock server, because they are UI behavior. The unit-formatting function is tested as an example-based test.
- Deployment items (5.1, 5.3, 5.4) are verified manually on the Pi: the image builds, the container starts, and it comes back after a reboot.

## Correctness Properties

*A property is a statement that must hold for all valid inputs. Each is implemented as one Hypothesis test.*

### Property 1: Result size and membership

For any list of Devices, `top_devices` returns exactly `min(len(list), 10)` Devices, and every returned Device is in the input list.

**Validates: Requirements 1.1, 1.4**

### Property 2: Ordering with deterministic tie-break

For any list of Devices, the result is ordered by score descending (current Bandwidth by default), and any adjacent Devices with equal score are ordered by MAC ascending.

**Validates: Requirements 1.2, 1.5**

### Property 3: Top selection is maximal

For any list of Devices, no Device left out of the result has a higher score than the lowest-ranked Device in the result.

**Validates: Requirements 1.1, 1.2**

### Property 4: Serialized Device contains required fields

For any Device, its API representation contains name, MAC, upload rate, download rate, and a Bandwidth equal to upload plus download.

**Validates: Requirements 1.3**

### Property 5: Secrets never appear in output

For any secret string used as the Deco password or username, and for any failure category raised by the DecoClient, the API error body, the exception message, and captured log output do not contain the secret.

**Validates: Requirements 2.4, 4.2**

### Property 6: Missing configuration is named

For any required setting removed from an otherwise valid environment, startup fails with a message that contains that setting's name.

**Validates: Requirements 4.4**

### Property 7: Window membership

For any sequence of recorded Samples and any current time, `stats_for` uses exactly the Samples no older than 60 seconds, and `sample_count` equals their number.

**Validates: Requirements 8.2, 8.3, 8.7**

### Property 8: Stats bounds

For any non-empty Stats_Window, `min <= avg <= max` holds for upload, download and Bandwidth, and `min` and `max` equal the smallest and largest Sample values.

**Validates: Requirements 8.3**

### Property 9: Time-weighted average and gap exclusion

For any Samples at increasing times, the average equals the sum of each Sample value times its weight divided by the total weight. Gaps longer than twice the polling interval have weight 0, so inserting a long gap between two runs of identical values never changes the average.

**Validates: Requirements 8.4, 8.5**

### Property 10: Absent devices and idle cleanup

For any poll sequence, a Device absent from a poll gains no Sample from it, and a Device with no Sample for 60 seconds has no stored Samples.

**Validates: Requirements 8.6, 8.9**

### Property 11: Network totals equal the sums

For any list of Devices reported online, `totals.device_count` equals their number, and the totals for upload, download and Bandwidth equal the sums over all of them, including Devices outside the Top_Devices.

**Validates: Requirements 11.1, 11.2**

### Property 12: Offline Devices are excluded

For any Deco client list with some entries marked not online, those entries appear in neither the Network_Totals nor the Top_Devices.

**Validates: Requirements 11.3**

### Property 13: Connection mapping is total

For any `connection_type` and `wire_type` values, the parsed Connection is one of `wired`, `wifi_2_4`, `wifi_5` or `None`.

**Validates: Requirements 12.1**


### Property 14: Usage adds up

For any sequence of polls, the total of all Usage_Buckets (upload plus download) equals the sum over consecutive poll pairs of rate times interval, leaving out intervals longer than twice the polling interval.

**Validates: Requirements 16.1, 16.2, 16.3**

### Property 15: Flushing does not change the results

For any sequence of polls and any points at which the counts are flushed to the database, the usage results read afterwards (bytes, seconds, minimum, maximum and average) are the same as without flushing, and no Usage is counted twice.

**Validates: Requirements 16.5, 17.5**

### Property 16: Series covers the range

For any range and any data, the series has exactly N points, one for each hour, in order, with zero for hours without Usage, and the sum of its points equals the total Usage of that Device in the range.

**Validates: Requirements 17.2, 17.3, 17.4**

### Property 17: Retention removes only old rows

For any rows and retention period, pruning deletes exactly the rows older than the period and keeps all others.

**Validates: Requirements 16.7**

### Property 18: Hourly rates are consistent
For any sequence of polls and any hour with counted Samples, for upload, download and total, the minimum is at most the average and the average is at most the maximum, the minimum and maximum equal the lowest and highest counted Sample rate of that hour, and the average equals the hour's bytes divided by its seconds counted.
**Validates: Requirements 16.11, 17.2**

### Property 19: The network row is the whole network
For any sequence of polls with several Devices, the network row's maximum total rate in an hour equals the highest sum of all Devices' rates at one poll in that hour, and is at most the sum of the Devices' own maximum total rates.
**Validates: Requirements 16.12**

### Property 20: Minutes add up to the hour
For any sequence of polls, for every hour and every Device, the sum of its Minute_Buckets' bytes and seconds equals the hourly bucket's, and the lowest and highest rates of the hourly bucket are the lowest and highest over its minutes.
**Validates: Requirements 20.1**

### Property 21: Minute series covers the range
For any data, the per-minute series has exactly 1,440 points, one for each minute in order, with no rates for minutes with nothing counted, and flushing at any point gives the same results as not flushing.
**Validates: Requirements 20.2, 20.5, 20.7**

### Property 22: Minute rows are kept for 26 hours
For any rows, a flush deletes exactly the Minute_Buckets older than 26 hours and keeps the rest.
**Validates: Requirements 20.3**
