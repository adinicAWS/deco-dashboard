# Deco Dashboard

> **Unofficial.** This project is not affiliated with or endorsed by TP-Link. TP-Link publishes
> no API for the Deco. This tool uses the same local web interface as the Deco app, so a
> firmware update can break it. It has been tested on one Deco setup only.

A web page that shows the 10 devices using the most bandwidth on a TP-Link Deco mesh.
It shows each device's current upload and download rate, plus the minimum, maximum and
time-weighted average over the last 60 seconds. The backend polls the Deco every 5 seconds.

## Usage history

The Deco app does not show usage over time. The dashboard estimates it for the last 24 hours,
minute by minute. Each poll (every 5 seconds) adds the device's download and upload rate times the
time since the last poll to the current minute. The totals go into a small SQLite database once a
minute. The full page shows them in a "Usage in the last 24 hours" section: pick the whole network
or one device, and choose between two views.

- **Data used:** a stacked area chart of download and upload bytes for each minute.
- **Speed:** a stacked area chart of the average download and upload rate for each minute, with a
  line at the highest total rate in that minute.

Hover over the chart, or tap it, to see the minute's data, average, maximum and minimum. The table
below the chart ranks devices by their usage in the last 24 hours. Choosing a row selects that device.

The amounts are estimates, because the Deco reports only current speeds. Time when the dashboard
or the Deco was not running is not counted, so it shows as a blank stretch in the chart. Devices
are identified by MAC address, so a phone that uses a random MAC address per network can appear as
more than one device.

Nothing older than 26 hours is kept, so the database stays small (about 6 MB for 35 devices) and
the chart never has long stretches of missing days. The database is `usage.db` in `DATA_DIR`. With
Docker Compose it lives in the `deco-data` volume, which keeps it across restarts and image updates.
An earlier version kept hourly totals in a table called `usage`. The app removes that table the
first time it opens the database.

To turn usage history off, set `USAGE_ENABLED=false`.

### Checking the estimates

Run this from a device on your network that is otherwise quiet. It downloads a file of known
size and prints how much usage the dashboard recorded for that device over the same time:

```bash
python scripts/check_usage.py --mac AA-BB-CC-DD-EE-01 \
  --dashboard http://<pi-address>:8088 \
  --download https://proof.ovh.net/files/100Mb.dat
```

Use the MAC address that the dashboard shows for the device running the script. The recorded
figure should be close to the download size. Other traffic from that device adds to it.

To try the chart without waiting a day, fill a database with made-up history and point the app at it:

```bash
python -m mock_deco.seed_usage ./data
```

## Security notes

- **The page has no login.** Anyone who can reach the port can see device names and MAC
  addresses. Run it on your LAN only. Do not forward the port to the internet. For remote
  access, put it behind a VPN or a reverse proxy that requires authentication.
- **Certificate checks are off for the Deco connection.** Deco units use self-signed
  certificates, so the client does not verify them. Use it on a network you trust.
- **Failed logins count.** The Deco allows a limited number of login attempts. The dashboard
  makes one attempt and stops if the password is wrong. The Deco unit lookup adds about four extra
  reads a minute with the default settings. If the Deco app and the dashboard keep ending each
  other's owner session, set `NODE_REFRESH_SECONDS=0`.
- Credentials are read from the environment only, are redacted from logs, and are never
  returned by the API. `.env` is excluded from git and from the Docker image.

## Pages

- **`/`** is the page for normal browsers. It shows every device in the top 10 with its MAC address,
  connection (wired, Wi-Fi 2.4 GHz or Wi-Fi 5 GHz), Deco unit, current rates, and the 60-second
  average, minimum and maximum. A line at the top shows the network totals and how many devices
  are online. It needs a current browser.
- **`/compact`** is a small page for embedding in another dashboard, such as a 460x285 px iframe on
  a Raspberry Pi kiosk. It shows five columns (rank, device, down, up, 60-second average) and works
  in old browsers.

```html
<iframe src="http://<pi-address>:8088/compact" width="460" height="285" frameborder="0"></iframe>
```

The app sends no `X-Frame-Options` header. If you put a reverse proxy in front of it, do not add one
that blocks framing.

## Configuration

Settings come from environment variables. Copy `.env.example` to `.env` and fill it in.
`.env` is git-ignored and is excluded from the Docker image.

| Variable | Default | Meaning |
|---|---|---|
| `DECO_HOST` | none | Address of the main Deco unit, such as `192.168.0.1` |
| `DECO_USERNAME` | none | Use `admin` |
| `DECO_PASSWORD` | none | The Deco owner's (TP-Link ID) password. Manager accounts do not work. |
| `POLL_INTERVAL_SECONDS` | `5` | How often the Deco is polled |
| `NODE_REFRESH_SECONDS` | `60` | How often to look up which Deco unit each device uses. `0` turns it off. |
| `USAGE_ENABLED` | `true` | Set to `false` to turn usage history off. |
| `DATA_DIR` | `data` (`/data` in the container) | Folder for the usage database |
| `BIND_HOST` | `0.0.0.0` | Listen address |
| `PORT` | `8088` | Listen port |

Logging in as the owner elsewhere, such as in the Deco app, ends other owner sessions.
If the Deco rejects the credentials, the dashboard stops trying until it is restarted, so
a wrong password does not use up the Deco's allowed login attempts. Fix `.env`, then restart.

## Run on the Raspberry Pi

Requires Docker with the Compose plugin. GitHub Actions builds the `linux/arm/v7` image on
every push to `main` and publishes it to `ghcr.io/adinicaws/deco-dashboard`.

```bash
git clone https://github.com/adinicAWS/deco-dashboard.git && cd deco-dashboard
cp .env.example .env
nano .env                      # set DECO_HOST and DECO_PASSWORD
docker compose pull
docker compose up -d
```

If the pull is denied, the package is private. Either make it public (GitHub, package
settings, change visibility) or log in on the Pi with `docker login ghcr.io` using a
personal access token that has `read:packages`.

Open `http://<pi-address>:8088/`. Check the service with `curl http://localhost:8088/health`.
The container uses `restart: unless-stopped`, so it starts again after the Pi reboots.

Update to the latest version, once the GitHub Actions run for the new commit is green:

```bash
git pull                      # updates compose.yaml, the README and the scripts
docker compose pull           # updates the image that holds the app
docker compose up -d
```

`git pull` matters because `compose.yaml` can change between versions (for example the `deco-data`
volume for usage history). Your `.env` is not in git, so `git pull` never changes it.
Logs: `docker compose logs -f`. Stop: `docker compose down`.

### Building on the Pi instead

Use this if you do not want to pull the published image:

```bash
docker compose build
docker compose up -d
```

### Checking the build on armv7l

Only needed if you build on the Pi. After `docker compose build`:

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

- `GET /api/top-devices`: up to 10 devices with rates, 60-second stats, connection and Deco unit, plus `totals` (device count and summed rates across all devices). If a poll fails
  but earlier data exists, the response still contains that data, with an `error` category
  and the time of the last good update. With no data, it returns 502 or 503 and
  `{"error": "<category>"}` (`unreachable`, `auth_failed`, `bad_response`, or `starting`).
- `GET /compact`: the compact page. `GET /`: the full page.
- `GET /api/usage/series?mac=<MAC>`: 1,440 points, one per minute for the last 24 hours, each with bytes, seconds counted, and average, minimum and maximum rates. Leave out `mac` for the whole network.
- `GET /api/usage/devices`: per-device download and upload totals for the last 24 hours, ranked, and the network totals. Both return 404 when usage history is turned off.
- `GET /health`: `{"status": "ok"}` while the service is running.

Rates are in bytes per second in the API and shown as bit rates (kbit/s, Mbit/s, Gbit/s) on the page.

## License and credits

MIT License, see `LICENSE`. The Deco login and client-list protocol follows
[amosyuen/ha-tplink-deco](https://github.com/amosyuen/ha-tplink-deco) (MIT).
