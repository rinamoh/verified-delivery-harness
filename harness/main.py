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
import os
import logging

import uvicorn

from . import config

config.load_dotenv()  # before the model roles are read, so VDH_MODEL_* in .env take effect
from .frontdoor import FrontDoor
from .orders import OrderPipeline
from .records import Records
from .llm import ROLES
from .relay import Relay
from .traffic import Traffic
from .store import Store

# What describe reports. Update these when the stage loop's routing is configured.
HARNESSES: list[str] = ["vdh-stage-loop"]
MODELS: list[str] = sorted(set(m for m in ROLES.values()))


def build_app():
    settings = config.load()
    store = Store(settings.db_path)
    records = Records(settings.records_dir)
    traffic = Traffic(store)
    pipeline = OrderPipeline(store, records, traffic, settings.workdir,
                             relay=bool(settings.relay_url and settings.relay_key),
                             public_url=os.environ.get("VDH_PUBLIC_URL", ""))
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
    if use_relay:  # first: Sim Hours' health checks (5 s) must be answered from the first second
        logging.getLogger("vdh.relay").info("relay on: %s", settings.relay_url)
        tasks.append(asyncio.create_task(Relay(settings.relay_url, settings.relay_key, door).run()))

    async def resume() -> None:
        # In the background: restarting earlier apps takes seconds each, and before 16 Dec it ran before the
        # relay started, so "Check health" and "Check contract" timed out right after a restart.
        for line in await door.resume():
            logging.getLogger("vdh").info("resume: %s", line)

    tasks.append(asyncio.create_task(resume()))
    await asyncio.gather(*tasks)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve())


if __name__ == "__main__":
    main()
