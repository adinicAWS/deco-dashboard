# Implementation Plan

## Overview

Build the Deco Dashboard in Python: configuration, ranking, Deco client with a mock server, poller and API, frontend, and Raspberry Pi deployment, all developed inside a devcontainer.

## Tasks

- [x] 1. Set up devcontainer and project skeleton
  - [x] 1.1 Create `.devcontainer/devcontainer.json` on a Debian bookworm-based Python 3.11 image, with git, forwarded port 8088, `postCreateCommand` to install dependencies, and `--env-file` support for `.env`
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.6_
  - [x] 1.2 Create `pyproject.toml` (Python 3.11, FastAPI, uvicorn, httpx, pydantic-settings, cryptography; dev: pytest, pytest-asyncio, hypothesis, respx), package layout, `.gitignore` (includes `.env`), and `.env.example`
    - _Requirements: 4.3, 6.2, 6.6_

- [x] 2. Implement configuration and logging
  - [x] 2.1 Implement `config.py` with `Settings`, defaults (poll 5s), and fail-fast messages naming missing settings
    - _Requirements: 2.5, 4.1, 4.4, 5.5_
  - [x]* 2.2 Write property test for missing configuration
    - **Property 6: Missing configuration is named**
    - **Validates: Requirements 4.4**
  - [x] 2.3 Implement `logging_setup.py` secret-redaction filter
    - _Requirements: 4.2_

- [x] 3. Implement domain model and ranking
  - [x] 3.1 Implement `Device`, `Snapshot`, and `top_devices` in `models.py` and `ranking.py`
    - _Requirements: 1.1, 1.2, 1.4, 1.5_
  - [x]* 3.2 Write property test for result size and membership
    - **Property 1: Result size and membership**
    - **Validates: Requirements 1.1, 1.4**
  - [x]* 3.3 Write property test for ordering and tie-break
    - **Property 2: Ordering with deterministic tie-break**
    - **Validates: Requirements 1.2, 1.5**
  - [x]* 3.4 Write property test for maximal selection
    - **Property 3: Top selection is maximal**
    - **Validates: Requirements 1.1, 1.2**

- [x] 4. Implement the Deco client and mock server
  - [x] 4.1 Research the Deco local API against an open-source reference, then implement `DecoClient` (login, list clients, one re-login retry, `DecoError` categories)
    - _Requirements: 2.1, 2.2, 2.3, 2.4_
  - [x] 4.2 Implement `mock_deco/` server mimicking the login and client-list endpoints with randomized rates, and a run script
    - _Requirements: 6.5, 7.1_
  - [x] 4.3 Write example tests for `DecoClient` using mocked HTTP: login, parsing, re-login on expiry, unreachable, auth failure, malformed response
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 7.3_

- [x] 5. Checkpoint
  - Ensure all tests pass in the devcontainer, ask the user if questions arise.

- [x] 6. Implement poller and API
  - [x] 6.0 Implement `stats.py` (`Sample`, `RateStats`, `StatsStore`) with the 60-second window, time-weighted average, gap exclusion, and idle-device cleanup
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.9_
  - [x]* 6.0a Write property tests for window membership, stats bounds, time-weighted average with gap exclusion, and absent-device cleanup
    - **Property 7: Window membership**
    - **Property 8: Stats bounds**
    - **Property 9: Time-weighted average and gap exclusion**
    - **Property 10: Absent devices and idle cleanup**
    - **Validates: Requirements 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.9**
  - [x] 6.1 Implement `poller.py` as a sequential loop that skips missed cycles, records Samples on success, keeps the previous snapshot and Samples on error, reuses the Deco_Client session, and stops polling after `auth_failed`
    - _Requirements: 2.5, 2.6, 8.1, 9.1, 9.2, 9.3, 9.4, 9.5_
  - [x] 6.2 Implement `app.py` with `/api/top-devices` (including Rate_Stats, `stats_window_seconds`, and the last successful update time alongside any error), `/health`, static mount, and error mapping that exposes category only
    - _Requirements: 1.1, 1.3, 2.4, 5.6, 8.7, 8.8, 9.4_
  - [x]* 6.3 Write property test for Device serialization
    - **Property 4: Serialized Device contains required fields**
    - **Validates: Requirements 1.3**
  - [x]* 6.4 Write property test that secrets never appear in output
    - **Property 5: Secrets never appear in output**
    - **Validates: Requirements 2.4, 4.2**
  - [x] 6.5 Write example tests for poller caching (call count stays constant across many requests), no overlapping polls, one login across many polls, stop after `auth_failed`, failed poll keeping data and excluding it from stats, health endpoint, and API error body
    - _Requirements: 2.6, 5.6, 7.1, 8.8, 9.1, 9.2, 9.3, 9.4, 9.5_

- [x] 7. Implement the frontend
  - [x] 7.1 Create `static/index.html`, `app.js`, and `style.css` showing the table, human-readable rate units, auto-refresh at the reported interval, min, max and average columns for the 60-second window, error banner that keeps the last list, and last-update time
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 8.10_
  - [x]* 7.2 Write example tests for the rate-formatting function
    - _Requirements: 3.3_

- [x] 8. Implement Raspberry Pi deployment
  - [x] 8.1 Create `Dockerfile` (`python:3.11-slim-bookworm`, piwheels extra index, non-root user, `linux/arm/v7`) and `compose.yaml` (`restart: unless-stopped`, `env_file: .env`, published port 8088, project-specific container name `deco-dashboard`)
    - _Requirements: 5.1, 5.2, 5.4, 5.5_
  - [x] 8.2 Write install and start steps for the Pi in `README.md`, including how to verify the build on armv7l and the fallback if a wheel is missing
    - _Requirements: 5.3_
  - [x]* 8.3 Write a smoke test that checks the Dockerfile and Compose file exist and `.gitignore` excludes `.env`
    - _Requirements: 4.3, 5.2_

- [x] 9. Final checkpoint
  - Ensure all tests pass in the devcontainer, run the app against the mock server, ask the user if questions arise.

- [x] 10. Split the frontend into two pages
  - [x] 10.1 Move the current page to the compact page (`compact.html`, `compact.js`, `compact.css`, unconditional compact styles, old-style JavaScript), add the `GET /compact` route, and point `format.js` users at the shared file
    - _Requirements: 10.2, 10.3, 10.4, 10.5, 10.6, 10.7, 10.10_
  - [x] 10.2 Write a new full page at `/` (`index.html`, `app.js`, `style.css`) with modern JavaScript and CSS and all current columns (MAC, total, min, max included)
    - _Requirements: 10.1, 10.8, 10.9, 10.10_
  - [x]* 10.3 Write example tests that run both page scripts against a stub page with real API output, and test the `/compact` and `/` routes
    - _Requirements: 10.1, 10.2, 10.3, 10.6_
- [x] 11. Implement network totals
  - [x] 11.1 In `DecoClient.list_clients`, skip clients reported not online; in `app.py`, add `totals` (count and sums over all devices) to the response
    - _Requirements: 11.1, 11.2, 11.3_
  - [x]* 11.2 Write property tests for totals and offline exclusion
    - **Property 11: Network totals equal the sums**
    - **Property 12: Offline Devices are excluded**
    - **Validates: Requirements 11.1, 11.2, 11.3**
  - [x] 11.3 Add the totals line to the full page
    - _Requirements: 11.4_
- [x] 12. Implement connection details
  - [x] 12.1 Add `connection` and `node` to `Device`, add a `Node` model, and parse the Connection in `DecoClient._parse_device`
    - _Requirements: 12.1_
  - [x]* 12.2 Write property test for the connection mapping
    - **Property 13: Connection mapping is total**
    - **Validates: Requirements 12.1**
  - [x] 12.3 Extend `mock_deco` with the unit list (`/admin/device`, `device_list`) and per-unit client lists
    - _Requirements: 12.2_
  - [x] 12.4 Add `list_nodes` and `list_node_clients` to `DecoClient` on a shared read helper with one re-login on session expiry, and add `NODE_REFRESH_SECONDS` to `Settings` (default 60, 0 disables)
    - _Requirements: 12.2, 12.3, 12.4_
  - [x] 12.5 Add the node refresher to `Poller` (runs on its interval in the same sequential loop, keeps the last map on failure, never changes the poll error state) and add `connection` and `node` to the API devices
    - _Requirements: 12.2, 12.3, 12.5_
  - [x] 12.6 Add Connection and Deco_Unit columns to the full page, with a dash for missing values, and add `formatConnection` to `format.js` with tests
    - _Requirements: 12.6_
  - [x] 12.7 Write example tests for unit-list parsing, the mapping refresh interval and disable setting, failure handling that keeps the old map, and one re-login per read
    - _Requirements: 12.3, 12.4, 12.5_
- [x] 13. Checkpoint
  - Run all tests, run the app against the mock Deco and check both pages, update the README, ask the user if questions arise.

- [x] 14. Implement the demo data indicator
  - [x] 14.1 Make the mock Deco add `"mock": true` to its replies, set `DecoClient.demo` when it sees the field, and expose it through the poller as `"demo": true` in the API response (only when true)
    - _Requirements: 13.1, 13.2_
  - [x] 14.2 Show a "Demo data" label on the full page and not on the compact page
    - _Requirements: 13.3, 13.4_
  - [x]* 14.3 Write example tests for the flag against the mock and a real-style reply, the API field, and the label on both pages
    - _Requirements: 13.1, 13.2, 13.3, 13.4_

- [ ] 15. Make the full page responsive
  - [x] 15.1 Add `formatSummary` to `format.js`; in `app.js` add the summary and toggle cells to each row, a single click handler on the table body, and the set of open MACs that survives refreshes, with `aria-expanded` on the toggle button
    - _Requirements: 14.3, 14.4, 14.5, 14.8, 14.9_
  - [x] 15.2 Add the narrow-screen styles to `style.css` (table to cards at 700 px and below, hidden header, wrapped header and totals, no horizontal scroll from 320 px)
    - _Requirements: 14.1, 14.2, 14.6, 14.7_
  - [x]* 15.3 Write example tests for `formatSummary`, for the toggle and open-state behaviour across refreshes, and check the stylesheet has the 700 px rule
    - _Requirements: 14.3, 14.4, 14.5, 14.8_
  - [ ] 15.4 Add narrow frames (390 px and 320 px) to the local test page and check them
    - _Requirements: 14.2, 14.6, 14.7_

- [ ] 16. Add the light and dark theme toggle
  - [x] 16.1 Add `theme.js` (read, apply, cycle, save) loaded in the head of `index.html`, the theme button in the header, its wiring in `app.js`, and the `[data-theme]` rules in `style.css`
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5, 15.6, 15.7_
  - [x]* 16.2 Write example tests for the theme cycle, saved choice, invalid or unavailable storage, and that the compact page has no theme button
    - _Requirements: 15.1, 15.4, 15.5, 15.7_
  - [ ] 16.3 Check both themes on the local test page
    - _Requirements: 15.2, 15.3_

- [x] 17. Record usage
  - [x] 17.1 Add `DATA_DIR` and `USAGE_RETENTION_DAYS` to `Settings`, `.env.example`, `.gitignore` (`data/`), and a named volume for `/data` in `compose.yaml` and the `Dockerfile` (`/data` owned by the app user)
    - _Requirements: 16.4, 16.7, 16.8_
  - [x] 17.2 Implement `usage.py`: `UsageTracker` (estimates, gap rule, hourly buckets with seconds counted and minimum and maximum rates, the whole-network bucket, pending counts) and `UsageStore` (schema, WAL, upsert flush with MIN and MAX merging, prune, reads that add pending counts, worker-thread calls, in-memory limit on failure)
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.7, 16.9, 16.10, 16.11, 16.12, 17.5_
  - [x]* 17.3 Write property tests for totals, flush equivalence, series coverage, and retention
    - **Property 14: Usage adds up**
    - **Property 15: Flushing does not change the results**
    - **Property 16: Series covers the range**
    - **Property 17: Retention removes only old rows**
    - **Property 18: Hourly rates are consistent**
    - **Property 19: The network row is the whole network**
    - **Validates: Requirements 16.1, 16.2, 16.3, 16.5, 16.7, 16.11, 16.12, 17.2, 17.3, 17.4, 17.5**
  - [x] 17.4 Connect the tracker to the poller, and start the flush, daily prune and shutdown flush in `app.py`
    - _Requirements: 16.1, 16.5, 16.7, 16.10_
  - [x]* 17.5 Write example tests for restart continuation, a gap after an outage, an unwritable database (polling continues, history reported unavailable), and retention 0
    - _Requirements: 16.8, 16.9, 16.10_
- [x] 18. Implement the usage API
  - [x] 18.1 Add `GET /api/usage/devices` and `GET /api/usage/series` (with seconds and average, minimum and maximum rates per hour) with range and MAC validation
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.6, 17.7, 17.8_
  - [x]* 18.2 Write example tests for both endpoints, the 400 responses, zero-filled hours, the estimate flag, and results that include unflushed Usage
    - _Requirements: 17.1, 17.2, 17.5, 17.6, 17.7_
- [x] 19. Implement the usage charts
  - [x] 19.1 Add `formatBytes` to `format.js`, with tests
    - _Requirements: 18.5_
  - [x] 19.2 Add the Usage section to the full page: range buttons, a Data used and Speed view switch, device choice, SVG stacked bars (and the peak marker in the Speed view) with a hover and tap readout that includes the minimum, the device table, the estimate note, empty and unavailable messages, and a refresh of at most once a minute
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.8, 18.9, 18.10_
  - [x] 19.3 Style the section for both themes and for widths from 320 px
    - _Requirements: 18.7_
  - [x]* 19.4 Write example tests for the chart builder and the section's behaviour against a stub page, and check the compact page is unchanged
    - _Requirements: 18.3, 18.4, 18.6, 18.9, 18.11_
- [x] 20. Check the estimates and document
  - [x] 20.1 Write `scripts/check_usage.py` that reads the recorded Usage of a device before and after a transfer of known size and prints both
    - _Requirements: 19.1_
  - [x] 20.2 Update the README (usage feature, `DATA_DIR`, `USAGE_RETENTION_DAYS`, the volume and how to back it up, the accuracy check)
    - _Requirements: 19.2_
- [ ] 21. Checkpoint
  - Run all tests, run the app against the mock Deco with a few minutes of history, check the charts in both themes and on narrow frames, run the accuracy check on the real Deco, ask the user if questions arise.

- [x] 22. Simplify usage history to the last 24 hours, per minute
  - [x] 22.1 In `UsageTracker` and `UsageStore`, replace the hourly buckets with per-minute buckets: one `usage_minute` table, a flush that upserts and deletes rows older than 26 hours in one transaction, and reads of the last 1,440 minutes that add pending counts. Replace `USAGE_RETENTION_DAYS` with `USAGE_ENABLED` in `Settings`, `.env.example` and the settings tests
    - _Requirements: 16.3, 16.4, 16.5, 16.7, 16.8, 16.11, 16.12, 17.2, 17.4_
  - [x] 22.2 Remove `range` from both usage endpoints (the last 24 hours only), keep the `mac` check, and change the seed helper to fill per-minute rows for the last 24 hours
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.6_
  - [x]* 22.3 Update the usage tests and property tests to per-minute buckets
    - **Property 14: Usage adds up**
    - **Property 15: Flushing does not change the results**
    - **Property 16: Series covers the range**
    - **Property 17: Old rows are deleted and only old rows**
    - **Property 18: Rates are consistent**
    - **Property 19: The network row is the whole network**
    - **Validates: Requirements 16.1, 16.2, 16.3, 16.5, 16.7, 16.11, 16.12, 17.1, 17.2, 17.3, 17.4, 17.5**
  - [x] 22.4 In the page, remove the range buttons, ask for the 24-hour data, build the stacked area paths and the peak line in `chart-model.js`, find the point under the pointer from its position on one overlay rectangle, label the time axis every 4 hours, and show the minute in the readout
    - _Requirements: 18.1, 18.3, 18.4, 18.5, 18.6_
  - [x]* 22.5 Update the frontend tests: the chart model, the element count of the areas, the pointer lookup, and the requests made
    - _Requirements: 18.3, 18.4, 18.5, 18.6_
  - [x] 22.6 Update the README (last 24 hours, per minute, size, and how to drop the old hourly table) and the `Dockerfile`, `compose.yaml` and `.env.example` if needed
    - _Requirements: 16.7, 16.8_
- [ ] 23. Checkpoint
  - Run all tests, run the app against the mock Deco with seeded and live history, check the chart on a wide screen and a phone frame, ask the user if questions arise.

## Task Dependency Graph

```json
{
"waves": [
  { "id": 0, "tasks": ["1.1", "1.2"] },
  { "id": 1, "tasks": ["2.1", "3.1"] },
  { "id": 2, "tasks": ["2.2", "2.3", "3.2", "3.3", "3.4", "4.1"] },
  { "id": 3, "tasks": ["4.2", "4.3"] },
  { "id": 4, "tasks": ["5"] },
  { "id": 5, "tasks": ["6.0"] },
  { "id": 6, "tasks": ["6.0a", "6.1"] },
  { "id": 7, "tasks": ["6.2"] },
  { "id": 8, "tasks": ["6.3", "6.4", "6.5", "7.1", "8.1"] },
  { "id": 9, "tasks": ["7.2", "8.2", "8.3"] },
  { "id": 10, "tasks": ["9", "10.1", "11.1", "12.1", "12.3"] },
  { "id": 11, "tasks": ["10.2", "11.2", "12.2", "12.4"] },
  { "id": 12, "tasks": ["12.5"] },
  { "id": 13, "tasks": ["10.3", "11.3", "12.6", "12.7"] },
  { "id": 14, "tasks": ["13"] },
  { "id": 15, "tasks": ["14.1"] },
  { "id": 16, "tasks": ["14.2", "14.3"] },
  { "id": 17, "tasks": ["15.1", "15.2"] },
  { "id": 18, "tasks": ["15.3", "15.4"] },
  { "id": 19, "tasks": ["16.1"] },
  { "id": 20, "tasks": ["16.2", "16.3"] },
  { "id": 21, "tasks": ["17.1", "17.2"] },
  { "id": 22, "tasks": ["17.3", "17.4", "19.1"] },
  { "id": 23, "tasks": ["17.5", "18.1"] },
  { "id": 24, "tasks": ["18.2", "19.2"] },
  { "id": 25, "tasks": ["19.3", "19.4", "20.1"] },
  { "id": 26, "tasks": ["20.2"] },
  { "id": 27, "tasks": ["21"] },
  { "id": 28, "tasks": ["22.1"] },
  { "id": 29, "tasks": ["22.2", "22.4"] },
  { "id": 30, "tasks": ["22.3", "22.5", "22.6"] },
  { "id": 31, "tasks": ["23"] }
]
}
```

## Notes
- Tasks 17 to 21 built usage history with hourly buckets and a 365-day retention. Task 22 replaces that with per-minute buckets for the last 24 hours only, so the 7 and 30 day ranges and the retention setting are gone.

- Tasks marked with `*` are optional tests and can be skipped for a faster first version.
- TP-Link publishes no official Deco API, so task 4.1 includes a research step against an open-source reference.
