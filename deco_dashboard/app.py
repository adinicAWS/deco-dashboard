"""FastAPI app: top-devices API, health endpoint, static page (Req 1, 2.4, 5.6, 8.7)."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import load_settings
from .deco_client import AUTH_FAILED, UNREACHABLE, DecoClient
from .logging_setup import setup_logging
from .models import Device
from .poller import Poller
from .ranking import top_devices
from .stats import WINDOW_SECONDS, MetricStats, RateStats
from .usage import RANGES, UsageStore, UsageTracker

STATIC_DIR = Path(__file__).parent / "static"
USAGE_FLUSH_SECONDS = 60.0
USAGE_PRUNE_SECONDS = 86400.0
MAC_PATTERN = re.compile(r"^[0-9A-F]{2}(-[0-9A-F]{2}){5}$")
STARTING = "starting"  # no poll has finished yet

# Error category -> HTTP status for the no-data case (Req 2.4).
_STATUS = {UNREACHABLE: 503, AUTH_FAILED: 502}


def _metric(m: MetricStats) -> dict[str, Any]:
    return {"min": m.min, "max": m.max, "avg": m.avg}


def compute_totals(devices: list[Device]) -> dict[str, int]:
    """Device count and summed rates over all devices (Req 11.1, 11.2)."""
    up = sum(d.up_bps for d in devices)
    down = sum(d.down_bps for d in devices)
    return {"device_count": len(devices), "up_bps": up, "down_bps": down, "bandwidth_bps": up + down}


def serialize_device(d: Device, stats: RateStats | None, node: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": d.name,
        "mac": d.mac,
        "up_bps": d.up_bps,
        "down_bps": d.down_bps,
        "bandwidth_bps": d.bandwidth_bps,
        "connection": d.connection,
        "node": node,
        "stats": None,
    }
    if stats is not None:
        out["stats"] = {
            "sample_count": stats.sample_count,
            "up_bps": _metric(stats.up),
            "down_bps": _metric(stats.down),
            "bandwidth_bps": _metric(stats.bandwidth),
        }
    return out


async def _usage_loop(store: UsageStore, retention_days: int, wall_time: Callable[[], float],
                      interval: float = USAGE_FLUSH_SECONDS) -> None:
    """Save pending usage every minute and delete expired usage once a day."""
    last_prune = float("-inf")
    while True:
        now = wall_time()
        if now - last_prune >= USAGE_PRUNE_SECONDS:
            await asyncio.to_thread(store.prune, now, retention_days)
            last_prune = now
        await asyncio.sleep(interval)
        await asyncio.to_thread(store.flush)


def create_app(
    poller: Poller | None = None,
    *,
    start_poller: bool = True,
    store: UsageStore | None = None,
    retention_days: int = 365,
    wall_time: Callable[[], float] = time.time,
) -> FastAPI:
    """Build the app. With no poller given, build one (and the usage store) from the environment."""
    owned_client: DecoClient | None = None
    if poller is None:
        settings = load_settings()
        user = settings.deco_username.get_secret_value()
        password = settings.deco_password.get_secret_value()
        setup_logging([user, password])
        owned_client = DecoClient(settings.deco_host, user, password)
        tracker = None
        retention_days = settings.usage_retention_days
        if retention_days > 0:
            tracker = UsageTracker(settings.poll_interval_seconds)
            store = UsageStore(Path(settings.data_dir) / "usage.db", tracker)
        poller = Poller(owned_client, settings.poll_interval_seconds,
                        node_refresh=settings.node_refresh_seconds, usage=tracker)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(poller.run()) if start_poller else None
        usage_task = None
        if store is not None and start_poller:
            await asyncio.to_thread(store.open)
            usage_task = asyncio.create_task(_usage_loop(store, retention_days, wall_time))
        try:
            yield
        finally:
            for t in (task, usage_task):
                if t:
                    t.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await t
            if store is not None and start_poller:
                await asyncio.to_thread(store.flush)  # keep the last minute of usage
                await asyncio.to_thread(store.close)
            if owned_client:
                await owned_client.aclose()

    app = FastAPI(title="Deco Dashboard", lifespan=lifespan)
    app.state.poller = poller

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/top-devices")
    async def api_top_devices() -> JSONResponse:
        snap = poller.snapshot
        if snap.updated_at is None:
            # Nothing cached yet: report the failure category, or that we are starting.
            category = snap.error or STARTING
            return JSONResponse({"error": category}, status_code=_STATUS.get(category, 502 if snap.error else 503))
        now = poller.now()
        stats = {d.mac: poller.stats.stats_for(d.mac, now) for d in snap.devices}

        def score(d: Device) -> float:
            # Rank by the 60-second average; use the current rate if there are no Samples.
            s = stats[d.mac]
            return s.bandwidth.avg if s else d.bandwidth_bps

        body: dict[str, Any] = {
            "updated_at": snap.updated_at.isoformat().replace("+00:00", "Z"),
            "poll_interval_seconds": poller.interval,
            "stats_window_seconds": int(WINDOW_SECONDS),
            "totals": compute_totals(snap.devices),
            "devices": [
                serialize_device(d, stats[d.mac], poller.node_map.get(d.mac))
                for d in top_devices(snap.devices, score=score)
            ],
        }
        if poller.demo:
            body["demo"] = True
        if snap.error:
            body["error"] = snap.error
        return JSONResponse(body)

    def _usage_reply(range_: str, build: Callable[[int], dict[str, Any]]) -> JSONResponse:
        if store is None:
            return JSONResponse({"error": "usage_disabled"}, status_code=404)
        hours = RANGES.get(range_)
        if hours is None:
            return JSONResponse({"error": "bad_request"}, status_code=400)
        body = {"range": range_, "estimate": True, **build(hours)}
        body["history_available"] = store.available
        return JSONResponse(body)

    @app.get("/api/usage/devices")
    async def api_usage_devices(range_: str = Query("24h", alias="range")) -> JSONResponse:
        hours = RANGES.get(range_)
        data = await asyncio.to_thread(store.devices, hours, wall_time()) if store and hours else {}
        return _usage_reply(range_, lambda _: data)

    @app.get("/api/usage/series")
    async def api_usage_series(range_: str = Query("24h", alias="range"), mac: str | None = None) -> JSONResponse:
        hours = RANGES.get(range_)
        key = None
        if mac is not None:
            key = mac.upper().replace(":", "-")
            if not MAC_PATTERN.match(key):
                return JSONResponse({"error": "bad_request"}, status_code=400) if store else \
                    JSONResponse({"error": "usage_disabled"}, status_code=404)
        points = await asyncio.to_thread(store.series, hours, key, wall_time()) if store and hours else []
        return _usage_reply(range_, lambda _: {"mac": key, "points": points})

    @app.get("/compact", include_in_schema=False)
    async def compact_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "compact.html")

    if STATIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


def main() -> None:
    import uvicorn

    settings = load_settings()
    uvicorn.run(create_app(), host=settings.bind_host, port=settings.port)
