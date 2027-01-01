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

- [ ] 9. Final checkpoint
  - Ensure all tests pass in the devcontainer, run the app against the mock server, ask the user if questions arise.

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
  { "id": 10, "tasks": ["9"] }
]
}
```

## Notes

- Tasks marked with `*` are optional tests and can be skipped for a faster first version.
- TP-Link publishes no official Deco API, so task 4.1 includes a research step against an open-source reference.
