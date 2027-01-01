"""FastAPI app: top-devices API, health endpoint, static page (Req 1, 2.4, 5.6, 8.7)."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import load_settings
from .deco_client import AUTH_FAILED, UNREACHABLE, DecoClient
from .logging_setup import setup_logging
from .models import Device
from .poller import Poller
from .ranking import top_devices
from .stats import WINDOW_SECONDS, MetricStats, RateStats

STATIC_DIR = Path(__file__).parent / "static"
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


def create_app(poller: Poller | None = None, *, start_poller: bool = True) -> FastAPI:
    """Build the app. With no poller given, build one from the environment."""
    owned_client: DecoClient | None = None
    if poller is None:
        settings = load_settings()
        user = settings.deco_username.get_secret_value()
        password = settings.deco_password.get_secret_value()
        setup_logging([user, password])
        owned_client = DecoClient(settings.deco_host, user, password)
        poller = Poller(owned_client, settings.poll_interval_seconds, node_refresh=settings.node_refresh_seconds)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(poller.run()) if start_poller else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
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
