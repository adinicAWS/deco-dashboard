"""Compare the usage the dashboard records with a download of known size.

Run it from a device on your network while that device is otherwise quiet. It downloads a
file, waits for the Deco's readings to catch up, and prints how much usage the dashboard
recorded for the device over the same time.

    python scripts/check_usage.py --mac AA-BB-CC-DD-EE-01 \\
        --dashboard http://192.168.68.210:8088 \\
        --download https://proof.ovh.net/files/100Mb.dat

--mac is the MAC address of the device running this script (see the dashboard's MAC column).
The dashboard's usage is an estimate worked out from the Deco's speed readings, so expect it
to be close but not exact. Other traffic from the same device during the test adds to the
recorded figure.
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx

SETTLE_SECONDS = 25  # lets the Deco's own averaging window and the next poll catch up


def recorded_bytes(client: httpx.Client, dashboard: str, mac: str) -> int:
    resp = client.get(f"{dashboard}/api/usage/series", params={"range": "24h", "mac": mac})
    resp.raise_for_status()
    points = resp.json()["points"]
    return sum(p["down_bytes"] + p["up_bytes"] for p in points)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mac", required=True, help="MAC address of this device, as shown by the dashboard")
    ap.add_argument("--dashboard", default="http://localhost:8088", help="address of the dashboard")
    ap.add_argument("--download", required=True, help="URL of a large file to download")
    args = ap.parse_args()
    mac = args.mac.upper().replace(":", "-")

    with httpx.Client(timeout=30) as api:
        try:
            before = recorded_bytes(api, args.dashboard, mac)
        except (httpx.HTTPError, KeyError) as exc:
            print(f"Could not read usage from the dashboard: {type(exc).__name__}")
            return 1
        print(f"Recorded before: {before:,} bytes. Downloading ...")
        started, received = time.time(), 0
        with httpx.stream("GET", args.download, timeout=60, follow_redirects=True) as resp:
            resp.raise_for_status()
            for chunk in resp.iter_bytes():
                received += len(chunk)
        took = time.time() - started
        print(f"Downloaded {received:,} bytes in {took:.0f} s ({received * 8 / took / 1e6:.0f} Mbit/s).")
        print(f"Waiting {SETTLE_SECONDS} s for the readings to catch up ...")
        time.sleep(SETTLE_SECONDS)
        after = recorded_bytes(api, args.dashboard, mac)

    delta = after - before
    print(f"Recorded after:  {after:,} bytes")
    print(f"Recorded during the test: {delta:,} bytes ({delta / received:.0%} of the download)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
