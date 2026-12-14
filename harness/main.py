"""Start the harness: `python -m harness.main`.

Reads settings from environment variables (see config.py), opens the store and
record files, and serves the front door on $PORT at the path /mcp.
Register https://<your tunnel address>/mcp in Sim Hours.
"""

from __future__ import annotations

import contextlib

import uvicorn

from . import config
from .frontdoor import FrontDoor
from .orders import OrderPipeline
from .records import Records
from .router import Router
from .store import Store

# What describe reports. Update these when the stage loop's routing is configured.
HARNESSES: list[str] = []
MODELS: list[str] = []


def build_app():
    settings = config.load()
    store = Store(settings.db_path)
    records = Records(settings.records_dir)
    router = Router(store)
    pipeline = OrderPipeline(store, records, router, settings.workdir)
    door = FrontDoor(settings, store, records, router, pipeline, harnesses=HARNESSES, models=MODELS)
    return settings, door


def main() -> None:
    settings, door = build_app()
    if not settings.registration_secret:
        raise SystemExit("Set SIMHOURS_REGISTRATION_SECRET (shown once when you register the harness in Sim Hours).")
    with contextlib.suppress(KeyboardInterrupt):
        uvicorn.run(door.asgi_app(), host="0.0.0.0", port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
