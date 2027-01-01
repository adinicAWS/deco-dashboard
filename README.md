# Deco Dashboard

> **Unofficial.** This project is not affiliated with or endorsed by TP-Link. TP-Link publishes
> no API for the Deco. This tool uses the same local web interface as the Deco app, so a
> firmware update can break it. It has been tested on one Deco setup only.

A web page that shows the 10 devices using the most bandwidth on a TP-Link Deco mesh.
It shows each device's current upload and download rate, plus the minimum, maximum and
time-weighted average over the last 60 seconds. The backend polls the Deco every 5 seconds.

## Security notes

- **The page has no login.** Anyone who can reach the port can see device names and MAC
  addresses. Run it on your LAN only. Do not forward the port to the internet. For remote
  access, put it behind a VPN or a reverse proxy that requires authentication.
- **Certificate checks are off for the Deco connection.** Deco units use self-signed
  certificates, so the client does not verify them. Use it on a network you trust.
- **Failed logins count.** The Deco allows a limited number of login attempts. The dashboard
  makes one attempt and stops if the password is wrong.
- Credentials are read from the environment only, are redacted from logs, and are never
  returned by the API. `.env` is excluded from git and from the Docker image.

## Configuration

Settings come from environment variables. Copy `.env.example` to `.env` and fill it in.
`.env` is git-ignored and is excluded from the Docker image.

| Variable | Default | Meaning |
|---|---|---|
| `DECO_HOST` | none | Address of the main Deco unit, such as `192.168.0.1` |
| `DECO_USERNAME` | none | Use `admin` |
| `DECO_PASSWORD` | none | The Deco owner's (TP-Link ID) password. Manager accounts do not work. |
| `POLL_INTERVAL_SECONDS` | `5` | How often the Deco is polled |
| `BIND_HOST` | `0.0.0.0` | Listen address |
| `PORT` | `8088` | Listen port |

Logging in as the owner elsewhere, such as in the Deco app, ends other owner sessions.
If the Deco rejects the credentials, the dashboard stops trying until it is restarted, so
a wrong password does not use up the Deco's allowed login attempts. Fix `.env`, then restart.

## Run on the Raspberry Pi

Requires Docker with the Compose plugin.

```bash
git clone <this repository> deco-dashboard && cd deco-dashboard
cp .env.example .env
nano .env                      # set DECO_HOST and DECO_PASSWORD
docker compose build
docker compose up -d
```

Open `http://<pi-address>:8088/`. Check the service with `curl http://localhost:8088/health`.
The container uses `restart: unless-stopped`, so it starts again after the Pi reboots.

Logs: `docker compose logs -f`. Stop: `docker compose down`.

### Checking the build on armv7l

This image has not been built on a Pi yet. After `docker compose build`:

```bash
uname -m                                    # armv7l
docker compose run --rm deco-dashboard python -c "import cryptography, pydantic_core; print('ok')"
```

If the build fails while compiling `cryptography` or `pydantic-core`, piwheels has no
wheel for that version. Pin an older version that piwheels has, or replace the dependency
with a lighter one (for example `pycryptodome` for the Deco client's RSA and AES code).

## Develop

The devcontainer installs everything and forwards port 8088.

```bash
pip install -e ".[dev]"
pytest

# Run against the mock Deco (no real hardware):
MOCK_DECO_PORT=8099 DECO_USERNAME=admin DECO_PASSWORD=mock python -m mock_deco &
DECO_HOST=http://127.0.0.1:8099 DECO_USERNAME=admin DECO_PASSWORD=mock python -m deco_dashboard
```

To test the connection to your real Deco: `python scripts/check_deco.py`. It makes one login
attempt and prints the busiest devices.

## API

- `GET /api/top-devices`: up to 10 devices with rates and 60-second stats. If a poll fails
  but earlier data exists, the response still contains that data, with an `error` category
  and the time of the last good update. With no data, it returns 502 or 503 and
  `{"error": "<category>"}` (`unreachable`, `auth_failed`, `bad_response`, or `starting`).
- `GET /health`: `{"status": "ok"}` while the service is running.

Rates are in bytes per second in the API and shown as bit rates (kbit/s, Mbit/s, Gbit/s) on the page.

## License and credits

MIT License, see `LICENSE`. The Deco login and client-list protocol follows
[amosyuen/ha-tplink-deco](https://github.com/amosyuen/ha-tplink-deco) (MIT).
