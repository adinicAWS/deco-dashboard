"""One-off, read-only check of the Deco connection.

Usage (from the project root, with DECO_* set in the environment or .env):

    python scripts/check_deco.py

It makes a single login attempt (no retries after a failed login, so a wrong
password costs one of the Deco's allowed attempts), fetches the client list
once, and prints the device count and the busiest devices. Credentials are never printed.

The speed units were checked against a real Deco with a large download. To
repeat the check, start a download on one device and run the script again: that
device's rate should be close to the download speed.
"""
from __future__ import annotations

import asyncio
import sys

from deco_dashboard.config import ConfigError, load_settings
from deco_dashboard.deco_client import DecoClient, DecoError
from deco_dashboard.logging_setup import setup_logging

HINTS = {
    "unreachable": "Could not connect. Check DECO_HOST and that this container can reach your LAN. "
    "ReadTimeout means the Deco answered too slowly (it can be slow under heavy traffic); "
    "ConnectError or ConnectTimeout means it could not be reached at all.",
    "auth_failed": "The Deco rejected the login or the session. DECO_USERNAME must be 'admin' and "
    "DECO_PASSWORD the Deco owner's (TP-Link ID) password. Manager accounts do not work. Logging "
    "in as the owner elsewhere, such as the Deco app, ends other sessions.",
    "bad_response": "The Deco answered in an unexpected format. The firmware may differ from the "
    "reference protocol.",
}


def mbit(bytes_per_sec: int) -> str:
    return f"{bytes_per_sec * 8 / 1_000_000:.2f} Mbit/s"


async def main() -> int:
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"Config error: {exc}")
        return 2
    setup_logging([settings.deco_username.get_secret_value(), settings.deco_password.get_secret_value()])

    client = DecoClient(
        settings.deco_host,
        settings.deco_username.get_secret_value(),
        settings.deco_password.get_secret_value(),
    )
    try:
        devices = await client.list_clients()
    except DecoError as exc:
        reason = f" ({exc.reason})" if exc.reason else ""
        print(f"FAILED: {exc.category}{reason}")
        print(HINTS.get(exc.category, ""))
        return 1
    finally:
        await client.aclose()

    print(f"OK: logged in and read {len(devices)} device(s)")
    ranked = sorted(devices, key=lambda d: d.bandwidth_bps, reverse=True)[:10]
    print(f"{'name':<24} {'mac':<17} {'up':>14} {'down':>14}")
    for d in ranked:
        print(f"{d.name[:24]:<24} {d.mac:<17} {mbit(d.up_bps):>14} {mbit(d.down_bps):>14}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
