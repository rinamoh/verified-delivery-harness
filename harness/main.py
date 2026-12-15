"""Start the harness: `python -m harness.main`.

Reads settings from environment variables (see config.py), opens the store and
record files, and serves the front door on $PORT at the path /mcp.

Two ways to reach Sim Hours (Sebrina chose: Relay first, HTTPS kept as a fallback):
  Relay: set SIMHOURS_RELAY_URL and SIMHOURS_RELAY_KEY. The harness connects out; no tunnel.
  HTTPS: set SIMHOURS_ENDPOINT_SECRET and register https://<public address>/mcp.
Both can be on at once; the local server always runs, because the apps and tests use it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

import uvicorn

from . import config
from .frontdoor import FrontDoor
from .orders import OrderPipeline
from .records import Records
from .relay import Relay
from .traffic import Traffic
from .store import Store

# What describe reports. Update these when the stage loop's routing is configured.
HARNESSES: list[str] = []
MODELS: list[str] = []


def build_app():
    settings = config.load()
    store = Store(settings.db_path)
    records = Records(settings.records_dir)
    traffic = Traffic(store)
    pipeline = OrderPipeline(store, records, traffic, settings.workdir)
    door = FrontDoor(settings, store, records, traffic, pipeline, harnesses=HARNESSES, models=MODELS)
    return settings, door


async def serve() -> None:
    settings, door = build_app()
    use_relay = bool(settings.relay_url and settings.relay_key)
    if not use_relay and not settings.endpoint_secret:
        raise SystemExit("Set SIMHOURS_RELAY_URL and SIMHOURS_RELAY_KEY (relay), "
                         "or SIMHOURS_ENDPOINT_SECRET (HTTPS), from My agents -> Endpoints in Sim Hours.")
    server = uvicorn.Server(uvicorn.Config(door.asgi_app(), host="0.0.0.0", port=settings.port, log_level="info"))
    tasks = [asyncio.create_task(server.serve())]
    if use_relay:
        logging.getLogger("vdh.relay").info("relay on: %s", settings.relay_url)
        tasks.append(asyncio.create_task(Relay(settings.relay_url, settings.relay_key, door).run()))
    await asyncio.gather(*tasks)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve())


if __name__ == "__main__":
    main()
