"""The front door (brief item 1): an MCP server that implements Factory contract v1.

Four tools, with the time limits the contract sets:
  describe      answers within 5 s     who we are, which coding harnesses and models we use
  submit_order  answers within 10 s    accepts an order and works on it in the background
  order_status  answers within 5 s     where an order is: queued ... live | failed
  deliver       answers within the scenario's deadline (60 s unless it says otherwise)
                                       passes a live request to the product's live version

Before any tool runs, SignatureMiddleware checks every POST (see signature.py).
The server answers with plain JSON, not a stream (json_response=True), because a
Cloudflare quick tunnel does not carry Server-Sent Events, and it keeps no
session between calls (stateless_http=True), so a restart loses nothing.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Awaitable, Callable

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from . import signature
from .config import Settings
from .records import Records
from .router import Router
from .store import Store

# The background work for an order: discovery, build, checks, deploy. Defined in orders.py.
Pipeline = Callable[[dict[str, Any]], Awaitable[None]]

# Margin kept back from the delivery deadline so our answer reaches Sim Hours in time.
DEADLINE_MARGIN_S = 5.0
# How long one app call may run in the background after we answered "deferred".
APP_TIMEOUT_S = 600.0


class SignatureMiddleware:
    """Reads the raw body once, checks the signature, then hands the same body to the MCP app."""

    def __init__(self, app: ASGIApp, settings: Settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["method"] == "GET" and scope["path"] == "/healthz":
            return await _json(send, 200, {"ok": True})
        if scope["method"] != "POST":
            return await self.app(scope, receive, send)
        body = b""
        more = True
        while more:
            msg = await receive()
            body += msg.get("body", b"")
            more = msg.get("more_body", False)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        try:
            signature.verify(self.settings.registration_secret, headers.get("authorization"),
                             headers.get("x-simhours-signature"), body, self.settings.signature_max_age_s)
        except signature.SignatureError as e:
            return await _json(send, 401, {"error": "unauthorized", "reason": str(e)})
        replayed = False

        async def replay() -> dict[str, Any]:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


async def _json(send: Send, status: int, obj: dict[str, Any]) -> None:
    data = json.dumps(obj).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode())]})
    await send({"type": "http.response.body", "body": data})


class FrontDoor:
    def __init__(self, settings: Settings, store: Store, records: Records, router: Router, pipeline: Pipeline,
                 harnesses: list[str] | None = None, models: list[str] | None = None):
        self.settings = settings
        self.store = store
        self.records = records
        self.router = router
        self.pipeline = pipeline
        self.harnesses = harnesses or []
        self.models = models or []
        self._tasks: set[asyncio.Task[None]] = set()
        self._pending: dict[str, asyncio.Task[tuple[dict[str, Any], str]]] = {}
        self.mcp = MCPServer(name=settings.name, version=settings.version)
        self._register_tools()

    # ------------------------------------------------------------------ tools
    def _register_tools(self) -> None:
        mcp = self.mcp

        @mcp.tool(description="Who this harness is: contract version, name, version, repo, coding harnesses and models.",
                  structured_output=True)
        async def describe() -> dict[str, Any]:
            return {
                "contract_version": "1",
                "name": self.settings.name,
                "version": self.settings.version,
                "repo_url": self.settings.repo_url,
                "harnesses": self.harnesses,
                "models": self.models,
            }

        @mcp.tool(description="Accept an order (new_product or change). Answers at once; the work runs in the background.",
                  structured_output=True)
        async def submit_order(order_id: str, kind: str, client_name: str, request_text: str,
                               world: dict[str, Any], run_id: str | None = None, product_id: str | None = None,
                               virtual_now: str | None = None, model_gateway: dict[str, Any] | None = None
                               ) -> dict[str, Any]:
            return await self.submit_order({
                "order_id": order_id, "run_id": run_id, "kind": kind, "product_id": product_id,
                "client_name": client_name, "request_text": request_text, "world": world,
                "virtual_now": virtual_now, "model_gateway": model_gateway,
            })

        @mcp.tool(description="Where an order is: state, stage, note and its release record.", structured_output=True)
        async def order_status(order_id: str) -> dict[str, Any]:
            return self.order_status(order_id)

        @mcp.tool(description="Pass one live request to the product's live version. Same request_id twice returns the first result.",
                  structured_output=True)
        async def deliver(product_id: str, request_id: str, kind: str, virtual_now: str,
                          payload: dict[str, Any] | None = None) -> dict[str, Any]:
            return await self.deliver({"product_id": product_id, "request_id": request_id, "kind": kind,
                                       "virtual_now": virtual_now, "payload": payload or {}})

    # ------------------------------------------------------------------ logic
    async def submit_order(self, o: dict[str, Any]) -> dict[str, Any]:
        if self.settings.kill_switch:
            return {"accepted": False, "product_id": o.get("product_id"), "message": "kill switch is on"}
        if o["kind"] not in ("new_product", "change"):
            return {"accepted": False, "product_id": o.get("product_id"), "message": f"unknown kind {o['kind']}"}
        if o["kind"] == "change" and not o.get("product_id"):
            return {"accepted": False, "product_id": None, "message": "a change order needs product_id"}
        if not o.get("product_id"):
            o["product_id"] = _product_id_for(o["client_name"], o["order_id"])
        is_new = self.store.add_order(o)
        if not is_new:
            existing = self.store.get_order(o["order_id"])
            assert existing is not None
            return {"accepted": True, "product_id": existing["product_id"], "message": "order already received"}
        self.store.ensure_product(o["product_id"], o.get("client_name"))
        task = asyncio.create_task(self._run_pipeline(o["order_id"]))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return {"accepted": True, "product_id": o["product_id"], "message": "accepted; working in the background"}

    async def _run_pipeline(self, order_id: str) -> None:
        order = self.store.get_order(order_id)
        assert order is not None
        try:
            await self.pipeline(order)
        except Exception as e:  # the order fails, the harness keeps serving
            self.store.set_order_state(order_id, "failed", note=f"{type(e).__name__}: {e}"[:500])

    def order_status(self, order_id: str) -> dict[str, Any]:
        o = self.store.get_order(order_id)
        if o is None:
            return {"state": "failed", "stage": None, "note": "unknown order_id", "release": None}
        return {"state": o["state"], "stage": o["stage"], "note": o["note"], "release": o["release"]}

    async def deliver(self, d: dict[str, Any]) -> dict[str, Any]:
        """Exactly once: claim the request_id, serve it once, and return the stored answer to every repeat."""
        received = time.time()
        budget = self.settings.deliver_deadline_s - DEADLINE_MARGIN_S
        run_id = self._run_id_for(d["product_id"])
        state, row = self.store.claim_delivery(d)

        if state == "done":
            assert row is not None
            self._record(run_id, d, row["result"], row["served_by_version"], received, repeat=True)
            return row["result"]

        if state == "in_progress":
            # The same request is being served right now (Sim Hours retried, or sent it twice). Wait for that one.
            task = self._pending.get(d["request_id"])
            if task is not None:
                try:
                    result, version = await asyncio.wait_for(asyncio.shield(task), timeout=budget)
                    return result
                except asyncio.TimeoutError:
                    pass
            deadline = received + budget
            while time.time() < deadline:
                done = self.store.get_delivery(d["request_id"])
                if done and done["state"] == "done":
                    return done["result"]
                await asyncio.sleep(0.2)
            return self._answer(d, "deferred", None, "still being handled; the first answer stands")

        # First time we see this request_id.
        task = asyncio.create_task(self._serve(d))
        self._pending[d["request_id"]] = task
        try:
            result, version = await asyncio.wait_for(asyncio.shield(task), timeout=budget)
        except asyncio.TimeoutError:
            # The app is still working. We keep the task running so its answer is stored for the retry,
            # and tell Sim Hours the request is accepted and will finish later.
            task.add_done_callback(lambda t: self._pending.pop(d["request_id"], None))
            return self._answer(d, "deferred", None, "accepted; still being handled")
        except Exception as e:
            self._pending.pop(d["request_id"], None)
            self.store.release_claim(d["request_id"])  # so Sim Hours' one retry can be served
            raise RuntimeError(f"delivery could not be served: {e}") from e
        self._pending.pop(d["request_id"], None)
        return result

    async def _serve(self, d: dict[str, Any]) -> tuple[dict[str, Any], str]:
        received = time.time()
        app_answer, version = await self.router.forward(d["product_id"], d, timeout_s=APP_TIMEOUT_S)
        status = app_answer.get("status")
        if status not in ("handled", "deferred", "rejected"):
            status = "rejected"
        result = self._answer(d, status, version, app_answer.get("summary"))
        self.store.finish_delivery(d["request_id"], result, version)
        self._record(self._run_id_for(d["product_id"]), d, result, version, received, repeat=False)
        return result, version

    @staticmethod
    def _answer(d: dict[str, Any], status: str, version: str | None, summary: str | None) -> dict[str, Any]:
        return {"request_id": d["request_id"], "status": status, "served_by_version": version, "summary": summary or ""}

    def _record(self, run_id: str | None, d: dict[str, Any], result: dict[str, Any], version: str | None,
                received: float, repeat: bool) -> None:
        self.records.delivery(run_id, request_id=d["request_id"], product_id=d["product_id"], kind=d.get("kind"),
                              virtual_now=d.get("virtual_now"), status=result["status"], served_by_version=version,
                              received_at=received, answered_at=time.time(), repeat=repeat,
                              summary=result.get("summary"))

    def _run_id_for(self, product_id: str) -> str | None:
        # The run a product belongs to is the run of its first order.
        with self.store._lock:
            r = self.store._db.execute(
                "SELECT run_id FROM orders WHERE product_id=? ORDER BY created_at LIMIT 1", (product_id,)).fetchone()
        return r["run_id"] if r else None

    # ------------------------------------------------------------------ ASGI app
    def asgi_app(self) -> ASGIApp:
        inner = self.mcp.streamable_http_app(
            json_response=True,
            stateless_http=True,
            # Host checks are for servers on a browser's localhost; ours sits behind a tunnel and checks signatures instead.
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        return SignatureMiddleware(inner, self.settings)


def _product_id_for(client_name: str, order_id: str) -> str:
    import re
    slug = re.sub(r"[^a-z0-9]+", "-", client_name.lower()).strip("-")[:40] or "product"
    return f"{slug}-{order_id[-8:]}"
