"""Deployment and the traffic channel (brief items 6, 7 and 8).

Each released version of a product runs as its own process on its own local port.
Every version speaks the same small "app contract":

    GET  /health   -> 200 {"ok": true, "version": "<version>"}
    POST /deliver  -> 200 {"status": "handled|deferred|rejected", "summary": "..."}
                      body: {product_id, request_id, kind, virtual_now, payload}

The traffic channel knows which version is live (products.live_version in the store) and
passes each delivery to it.

Blue-green change-over (Fowler 2010), in four steps:
  1. start the new version beside the old one;
  2. wait until its /health answers;
  3. switch the live pointer in one database transaction: deliveries that
     arrive from this moment go to the new version;
  4. let deliveries already inside the old version finish (drain), then stop it.
No delivery is dropped: each one is sent to exactly one version, the one that was
live when it arrived, and that version is recorded as served_by_version.
"""

from __future__ import annotations

import asyncio
import os
import socket
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .store import Store


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Running:
    product_id: str
    version: str
    base_url: str
    proc: asyncio.subprocess.Process | None
    inflight: int = 0
    drained: asyncio.Event = field(default_factory=asyncio.Event)


class Traffic:
    def __init__(self, store: Store, health_timeout_s: float = 60.0):
        self.store = store
        self.health_timeout_s = health_timeout_s
        self._running: dict[tuple[str, str], Running] = {}
        self._client = httpx.AsyncClient()

    # ---------- deployment ----------
    async def start_version(self, product_id: str, version: str, app_dir: Path, command: list[str],
                            env: dict[str, str], commit_sha: str | None = None) -> Running:
        """Start one version of an app as a process and wait until it is healthy."""
        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        full_env = {**os.environ, **env, "PORT": str(port), "APP_VERSION": version, "PRODUCT_ID": product_id}
        proc = await asyncio.create_subprocess_exec(*command, cwd=str(app_dir), env=full_env,
                                                    stdout=sys.stderr, stderr=sys.stderr)
        self.store.add_version(product_id, version, commit_sha, base_url)
        run = Running(product_id, version, base_url, proc)
        self._running[(product_id, version)] = run
        if not await self.wait_healthy(base_url, version):
            self.store.set_version_state(product_id, version, "failed")
            await self.stop(product_id, version)
            raise RuntimeError(f"{product_id} {version} did not become healthy in {self.health_timeout_s}s")
        self.store.set_version_state(product_id, version, "healthy")
        return run

    def attach_running(self, product_id: str, version: str, base_url: str, commit_sha: str | None = None) -> Running:
        """Register a version that something else already started (used in tests and the stand-in)."""
        self.store.add_version(product_id, version, commit_sha, base_url)
        run = Running(product_id, version, base_url, None)
        self._running[(product_id, version)] = run
        self.store.set_version_state(product_id, version, "healthy")
        return run

    async def wait_healthy(self, base_url: str, version: str) -> bool:
        deadline = time.monotonic() + self.health_timeout_s
        while time.monotonic() < deadline:
            try:
                r = await self._client.get(f"{base_url}/health", timeout=2.0)
                if r.status_code == 200 and r.json().get("version") == version:
                    return True
            except (httpx.HTTPError, ValueError):
                pass
            await asyncio.sleep(0.25)
        return False

    async def make_live(self, product_id: str, version: str) -> str | None:
        """Switch traffic to `version`, then drain and stop the old version in the background."""
        old = self.store.switch_live(product_id, version)
        if old and old != version:
            asyncio.create_task(self._drain_and_stop(product_id, old))
        return old

    async def _drain_and_stop(self, product_id: str, version: str, max_wait_s: float = 300.0) -> None:
        run = self._running.get((product_id, version))
        if not run:
            return
        if run.inflight > 0:
            try:
                await asyncio.wait_for(run.drained.wait(), timeout=max_wait_s)
            except asyncio.TimeoutError:
                pass
        await self.stop(product_id, version)

    async def stop(self, product_id: str, version: str) -> None:
        run = self._running.pop((product_id, version), None)
        if run and run.proc and run.proc.returncode is None:
            run.proc.terminate()
            try:
                await asyncio.wait_for(run.proc.wait(), timeout=10)
            except asyncio.TimeoutError:
                run.proc.kill()

    async def stop_all(self) -> None:
        for key in list(self._running):
            await self.stop(*key)
        await self._client.aclose()

    # ---------- traffic channel ----------
    async def forward(self, product_id: str, delivery: dict[str, Any], timeout_s: float,
                      path: str = "/deliver") -> tuple[dict[str, Any], str]:
        """Send one delivery (or, with path="/webhook", one event) to the version that is live right now.
        Returns (app answer, version that served it)."""
        version = self.store.live_version(product_id)
        if version is None:
            raise LookupError(f"no live version for product {product_id}")
        run = self._running.get((product_id, version))
        if run is None:
            row = self.store.get_version(product_id, version)
            if not row:
                raise LookupError(f"live version {version} of {product_id} is unknown")
            run = self.attach_running(product_id, version, row["base_url"], row.get("commit_sha"))
            self.store.switch_live(product_id, version)
        run.inflight += 1
        run.drained.clear()
        try:
            r = await self._client.post(f"{run.base_url}{path}", json=delivery, timeout=timeout_s)
            r.raise_for_status()
            return r.json(), version
        finally:
            run.inflight -= 1
            if run.inflight == 0:
                run.drained.set()
