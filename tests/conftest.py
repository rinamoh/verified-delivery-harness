"""Shared test setup: start a real front door on a free port, in-process, with its own data folder."""
from __future__ import annotations

import asyncio
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness.config import Settings  # noqa: E402
from harness.frontdoor import FrontDoor  # noqa: E402
from harness.records import Records  # noqa: E402
from harness.traffic import Traffic, free_port  # noqa: E402
from harness.store import Store  # noqa: E402
from standin.simclient import FrontDoorClient  # noqa: E402

SECRET = "whsec_" + __import__("base64").b64encode(b"test-endpoint-secret-32-bytes!!!").decode()


@asynccontextmanager
async def running_frontdoor(tmp: Path, pipeline=None, deadline_s: float = 60.0):
    settings = Settings(endpoint_secret=SECRET, port=free_port(), workdir=tmp / "work",
                        records_dir=tmp / "records", deliver_deadline_s=deadline_s)
    settings.workdir.mkdir(parents=True, exist_ok=True)
    store = Store(settings.db_path)
    records = Records(settings.records_dir)
    traffic = Traffic(store, health_timeout_s=20)

    async def noop(order):
        store.set_order_state(order["order_id"], "live", stage="test", note="test pipeline")

    door = FrontDoor(settings, store, records, traffic, pipeline or noop, harnesses=["test"], models=["none"])
    server = uvicorn.Server(uvicorn.Config(door.asgi_app(), host="127.0.0.1", port=settings.port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    client = FrontDoorClient(f"http://127.0.0.1:{settings.port}/mcp", SECRET)
    try:
        yield door, client
    finally:
        await client.close()
        await traffic.stop_all()
        server.should_exit = True
        await task


def echo_command() -> list[str]:
    return [sys.executable, str(ROOT / "tests" / "echo_app.py")]


def echo_env(count_file: Path, delay_s: float = 0.0) -> dict[str, str]:
    return {"ECHO_COUNT_FILE": str(count_file), "ECHO_DELAY_S": str(delay_s), "PYTHONPATH": str(ROOT)}


@__import__("pytest").fixture(autouse=True)
def _no_real_github(monkeypatch):
    """Tests never reach GitHub. OrderPipeline(github=None) sets GitHub up from the environment by itself, and
    .env is loaded into it, so on Sebrina's laptop each test run made real pantryloop-* repos in the org (18 Dec)."""
    from harness import github
    monkeypatch.setattr(github.GitHubApp, "from_env", classmethod(lambda cls: None))
    for k in [k for k in __import__("os").environ if k.startswith("VDH_GITHUB_")]:
        monkeypatch.delenv(k)
