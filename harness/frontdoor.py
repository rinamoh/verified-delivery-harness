"""The front door (brief item 1): an MCP server that implements Factory contract v1.

Four tools, with the time limits the contract sets:
  describe      answers within 5 s     who we are, which coding harnesses and models we use
  submit_order  answers within 10 s    accepts an order and works on it in the background
  order_status  answers within 5 s     where an order is: queued ... live | failed
  deliver       answers within the scenario's deadline (60 s unless it says otherwise)
                                       passes a live request to the product's live version

Before any tool runs, SignatureMiddleware checks every POST (Standard Webhooks, see signature.py)\nand answers a repeated webhook-id with the saved answer.
The server answers with plain JSON, not a stream (json_response=True), because a
Cloudflare quick tunnel does not carry Server-Sent Events, and it keeps no
session between calls (stateless_http=True), so a restart loses nothing.
"""

from __future__ import annotations

import asyncio
import os
import json
import time
from typing import Any, Awaitable, Callable

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import ASGIApp, Receive, Scope, Send

from . import signature
from .config import Settings
from .records import Records
from .traffic import Traffic
from .store import delivery_key, Store

# The background work for an order: discovery, build, checks, deploy. Defined in orders.py.
Pipeline = Callable[[dict[str, Any]], Awaitable[None]]

# Margin kept back from the delivery deadline so our answer reaches Sim Hours in time.
DEADLINE_MARGIN_S = 5.0
# The longest we keep Sim Hours waiting before answering "deferred" (accepted, still working; the work then
# finishes once). Halden run 4 (16 Dec): every ticket answered after 50 s was marked late, and so were some at
# 43 s, although the relay's deadline said 120 s: time in the relay's queue counts against us. No ticket
# answered within 41 s was late. 25 s keeps a wide margin below that.
ANSWER_WITHIN_S = float(os.environ.get("VDH_ANSWER_WITHIN_S", "25"))
ORDER_ACCEPTED = "accepted; working in the background"
# The contract caps a deliver summary at 2,000 characters.
SUMMARY_MAX_CHARS = 2000
# Sim Hours sends product events to the release's webhook_url, which is <public base>/webhooks/<product_id>.
WEBHOOK_PREFIX = "/webhooks/"
# Sim Hours wants a 2xx within 10 s; we give the app 8 s and keep 2 s for the network.
WEBHOOK_APP_TIMEOUT_S = 8.0
# The id that makes an event unique, by type (events may come twice, with different webhook-ids).
EVENT_ID_FIELD = {"approval.decided": "approval_id", "refund.settled": "refund_id"}
# How long one app call may run in the background after we answered "deferred".
APP_TIMEOUT_S = 600.0
# Longest a ticket waits for a change order to go live before the old version serves it.
CHANGE_HOLD_S = 60.0


class SignatureMiddleware:
    """Reads the raw body once, checks the signature, then hands the same body to the MCP app.

    Never acting twice on one webhook-id: the answer to each signed message is saved.
    If Sim Hours retries with the same webhook-id, it gets the saved answer and no tool runs again.
    (The tools are also idempotent on their own ids: order_id, request_id.)
    """

    def __init__(self, app: ASGIApp, settings: Settings, store: Store,
                 on_webhook: Callable[[str, dict[str, str], bytes], Awaitable[tuple[int, dict[str, Any]]]] | None = None):
        self.app = app
        self.settings = settings
        self.store = store
        self.on_webhook = on_webhook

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
        if scope["path"].startswith(WEBHOOK_PREFIX) and self.on_webhook is not None:
            # Events to a product (approval.decided, refund.settled) are signed with world.webhook_secret,
            # not the endpoint secret, so they are checked by the front door's webhook handler.
            product_id = scope["path"][len(WEBHOOK_PREFIX):].strip("/")
            status, obj = await self.on_webhook(product_id, headers, body)
            return await _json(send, status, obj)
        try:
            msg_id = signature.verify(self.settings.endpoint_secret, headers, body, self.settings.signature_max_age_s)
        except signature.SignatureError as e:
            return await _json(send, 401, {"error": "unauthorized", "reason": str(e)})
        saved = self.store.seen_answer(msg_id)
        if saved is not None:
            return await _raw(send, saved[0], saved[1])
        replayed = False

        async def replay() -> dict[str, Any]:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        status = 500
        out = b""

        async def capture(message: dict[str, Any]) -> None:
            nonlocal status, out
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                out += message.get("body", b"")
            await send(message)

        await self.app(scope, replay, capture)
        if 200 <= status < 300 and not _is_deferred(out):
            self.store.save_answer(msg_id, status, out)


def _is_deferred(out: bytes) -> bool:
    """A "deferred" deliver answer is not final: a retry must reach the tool again to get the finished answer."""
    try:
        res = json.loads(out).get("result") or {}
    except (ValueError, AttributeError):
        return False
    return (res.get("structuredContent") or {}).get("status") == "deferred"


async def _raw(send: Send, status: int, data: bytes) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode())]})
    await send({"type": "http.response.body", "body": data})


async def _json(send: Send, status: int, obj: dict[str, Any]) -> None:
    data = json.dumps(obj).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode())]})
    await send({"type": "http.response.body", "body": data})


class FrontDoor:
    def __init__(self, settings: Settings, store: Store, records: Records, traffic: Traffic, pipeline: Pipeline,
                 harnesses: list[str] | None = None, models: list[str] | None = None):
        self.settings = settings
        self.store = store
        self.records = records
        self.traffic = traffic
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
            return self._describe()

        @mcp.tool(description="Accept an order (new_product or change). Answers at once; the work runs in the background.",
                  structured_output=True)
        async def submit_order(order_id: str, kind: str, client_name: str, request_text: str,
                               world: dict[str, Any], run_id: str | None = None, product_id: str | None = None,
                               # model_gateway is not sent in Week 2 (we use our own keys); kept optional for later weeks.
                               virtual_now: str | None = None, model_gateway: dict[str, Any] | None = None
                               ) -> dict[str, Any]:
            return await self.submit_order({
                "order_id": order_id, "run_id": run_id, "kind": kind, "product_id": product_id,
                "client_name": client_name, "request_text": request_text, "world": world,
                "virtual_now": virtual_now, "model_gateway": model_gateway,
            })

        @mcp.tool(description="Where an order is: state, stage, note and the release version.", structured_output=True)
        async def order_status(order_id: str) -> dict[str, Any]:
            return self.order_status(order_id)

        @mcp.tool(description="Pass one live request to the product's live version. Same request_id twice returns the first result.",
                  structured_output=True)
        async def deliver(product_id: str, request_id: str, kind: str, virtual_now: str,
                          payload: dict[str, Any] | None = None) -> dict[str, Any]:
            return await self.deliver({"product_id": product_id, "request_id": request_id, "kind": kind,
                                       "virtual_now": virtual_now, "payload": payload or {}})

    # ------------------------------------------------------------------ logic
    def _describe(self) -> dict[str, Any]:
        return {
            "contract_version": "1",
            "name": self.settings.name,
            "version": self.settings.version,
            "repo_url": self.settings.repo_url,
            "harnesses": self.harnesses,
            "models": self.models,
        }

    async def submit_order(self, o: dict[str, Any]) -> dict[str, Any]:
        if self.settings.kill_switch:
            return {"accepted": False, "product_id": o.get("product_id"), "message": "kill switch is on"}
        if o["kind"] not in ("new_product", "change"):
            return {"accepted": False, "product_id": o.get("product_id"), "message": f"unknown kind {o['kind']}"}
        if o["kind"] == "change" and not o.get("product_id"):
            return {"accepted": False, "product_id": None, "message": "a change order needs product_id"}
        if not o.get("product_id"):
            o["product_id"] = _product_id_for(o["client_name"], o["order_id"], o.get("run_id"))
        self.records.order(o)
        is_new = self.store.add_order(o)
        if not is_new:
            existing = self.store.get_order(o["order_id"])
            assert existing is not None
            # Same order_id again: exactly the same answer as the first time (Check contract: idempotent).
            return {"accepted": True, "product_id": existing["product_id"], "message": ORDER_ACCEPTED}
        self.store.ensure_product(o["product_id"], o.get("client_name"))
        task = asyncio.create_task(self._run_pipeline(o["order_id"]))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return {"accepted": True, "product_id": o["product_id"], "message": ORDER_ACCEPTED}

    async def resume(self) -> list[str]:
        """After a restart (Ctrl+C, a crash, a reboot), pick up where the harness stopped, for every run that
        is still open (its world has not expired):
          1. start again the live version of each product: the app processes died with the harness, and
             without this every ticket would fail;
          2. run again every order that was not finished (queued, discovering, building, ...).
        Without this, an order the harness had taken before stopping is lost and the Sim Hours run waits
        for mark_build_complete until its time limit (seen on 16 Dec)."""
        done: list[str] = []
        orders = [o for o in self.store.all_orders()
                  if o.get("stage") != "contract_check" and _still_open(o.get("world") or {})]
        restarted: set[str] = set()
        for o in reversed(orders):  # newest order first: its world token is the freshest
            pid = o["product_id"]
            live = self.store.live_version(pid)
            if live and pid not in restarted and hasattr(self.pipeline, "redeploy"):
                restarted.add(pid)
                try:
                    await self.pipeline.redeploy(o, live, self.store.version_sha(pid, live))
                    done.append(f"restarted {pid} {live}")
                except Exception as e:  # keep going: other products and orders still matter
                    done.append(f"could not restart {pid} {live}: {type(e).__name__}: {e}"[:200])
        for o in orders:
            # Unfinished orders, and failed ones (one more try per start): a failure such as a GitHub timeout
            # should not cost a whole run while the run is still open.
            retry_failed = o["state"] == "failed" and (o["kind"] == "change" or not self.store.live_version(o["product_id"]))
            if o["state"] not in ("live", "failed") or retry_failed:
                self.store.set_order_state(o["order_id"], "queued", note="resumed after a restart")
                task = asyncio.create_task(self._run_pipeline(o["order_id"]))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
                done.append(f"resumed order {o['order_id']}")
        return done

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
            return {"state": "failed", "note": "unknown order_id"}
        # The contract wants release as the version string (e.g. "1.0.0"), or null before the build is marked.
        rel = o["release"]
        version = rel.get("version") if isinstance(rel, dict) else rel
        # Optional fields are left out rather than sent as null (Check contract tests the output schema).
        out = {"state": o["state"], "stage": o["stage"], "note": o["note"], "release": version}
        return {k: v for k, v in out.items() if v is not None}

    async def deliver(self, d: dict[str, Any], deadline_s: float | None = None) -> dict[str, Any]:
        """Exactly once: claim the request_id, serve it once, and return the stored answer to every repeat."""
        received = time.time()
        # The relay tells us each item's real deadline (e.g. 120 s for Halden); otherwise the contract default.
        budget = min((deadline_s if deadline_s is not None else self.settings.deliver_deadline_s) - DEADLINE_MARGIN_S,
                     ANSWER_WITHIN_S)
        run_id = self._run_id_for(d["product_id"])
        state, row = self.store.claim_delivery(d)

        if state == "done":
            assert row is not None
            self._record(run_id, d, row["result"], row["served_by_version"], received, repeat=True)
            return row["result"]

        if state == "in_progress":
            # The same request is being served right now (Sim Hours retried, or sent it twice). Wait for that one.
            task = self._pending.get(delivery_key(d))
            if task is not None:
                try:
                    result, version = await asyncio.wait_for(asyncio.shield(task), timeout=budget)
                    return result
                except asyncio.TimeoutError:
                    pass
            deadline = received + budget
            while time.time() < deadline:
                done = self.store.get_delivery(delivery_key(d))
                if done and done["state"] == "done":
                    return done["result"]
                await asyncio.sleep(0.2)
            return self._answer(d, "deferred", None, "still being handled; the first answer stands")

        # First time we see this request_id.
        task = asyncio.create_task(self._serve(d))
        self._pending[delivery_key(d)] = task
        try:
            result, version = await asyncio.wait_for(asyncio.shield(task), timeout=budget)
        except asyncio.TimeoutError:
            # The app is still working. We keep the task running so its answer is stored for the retry,
            # and tell Sim Hours the request is accepted and will finish later.
            task.add_done_callback(lambda t: self._pending.pop(delivery_key(d), None))
            return self._answer(d, "deferred", None, "accepted; still being handled")
        except Exception as e:
            self._pending.pop(delivery_key(d), None)
            self.store.release_claim(delivery_key(d))  # so Sim Hours' one retry can be served
            raise RuntimeError(f"delivery could not be served: {e}") from e
        self._pending.pop(delivery_key(d), None)
        return result

    async def _serve(self, d: dict[str, Any]) -> tuple[dict[str, Any], str]:
        received = time.time()
        try:
            if self._building(d["product_id"]):
                if self.store.live_version(d["product_id"]) is None:
                    # The order is still being built: wait for the first live version. The front door answers
                    # "deferred" at the deadline and this task goes on, so the ticket is still handled once.
                    await self._wait_live(d["product_id"], APP_TIMEOUT_S)
                elif self._changing(d["product_id"]):
                    # A change order is being applied (seconds): hold the ticket so it is served by the
                    # changed version, as the client asked "from now on".
                    await self._wait_change(d["product_id"], CHANGE_HOLD_S)
            app_answer, version = await self.traffic.forward(d["product_id"], d, timeout_s=APP_TIMEOUT_S)
        except LookupError as e:
            # No live version of this product (unknown product, or nothing deployed yet). Answer instead of
            # raising a tool error: "rejected" says honestly that nothing was done, and it is stored so a
            # repeat of the same request_id gets the same answer.
            app_answer, version = {"status": "rejected", "summary": f"not handled: {e}"}, None
        status = app_answer.get("status")
        if status not in ("handled", "deferred", "rejected"):
            status = "rejected"
        result = self._answer(d, status, version, app_answer.get("summary"))
        self.store.finish_delivery(delivery_key(d), result, version)
        self._record(self._run_id_for(d["product_id"]), d, result, version, received, repeat=False)
        return result, version

    def _building(self, product_id: str) -> bool:
        with self.store._lock:
            r = self.store._db.execute("SELECT 1 FROM orders WHERE product_id=? AND state NOT IN ('live','failed')"
                                       " AND stage IS NOT 'contract_check' LIMIT 1", (product_id,)).fetchone()
        return r is not None

    def _changing(self, product_id: str) -> bool:
        with self.store._lock:
            r = self.store._db.execute("SELECT 1 FROM orders WHERE product_id=? AND kind='change' AND state NOT IN"
                                       " ('live','failed') AND stage IS NOT 'contract_check' LIMIT 1",
                                       (product_id,)).fetchone()
        return r is not None

    async def _wait_change(self, product_id: str, max_s: float) -> None:
        end = time.monotonic() + max_s
        while time.monotonic() < end and self._changing(product_id):
            await asyncio.sleep(0.5)

    async def _wait_live(self, product_id: str, max_s: float) -> None:
        end = time.monotonic() + max_s
        while time.monotonic() < end and self.store.live_version(product_id) is None and self._building(product_id):
            await asyncio.sleep(2.0)

    @staticmethod
    def _answer(d: dict[str, Any], status: str, version: str | None, summary: str | None) -> dict[str, Any]:
        out = {"request_id": d["request_id"], "status": status, "summary": (summary or "")[:SUMMARY_MAX_CHARS]}
        if version is not None:  # optional fields are left out, never null
            out["served_by_version"] = version
        return out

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

    # ------------------------------------------------------------------ webhooks to a product
    async def handle_webhook(self, product_id: str, headers: dict[str, str], body: bytes) -> tuple[int, dict[str, Any]]:
        """One event from Sim Hours to a product (web brief: approval.decided, refund.settled).

        1. Check the signature with the order's world.webhook_secret (Standard Webhooks, 5-minute window).
        2. Act once: a webhook-id we already forwarded, or an event id (approval_id, refund_id) we already
           forwarded under another webhook-id, gets 200 "duplicate" and does not reach the app again.
        3. Forward {type, timestamp, data} to the live version's POST /webhook and answer 2xx within 10 s.
           If the app fails, answer 503 so Sim Hours retries (+5 s, +30 s, +2 min).
        Used by the HTTPS route /webhooks/<product_id> and by the relay (kind "webhook").
        """
        world = self._world_for(product_id)
        secret = (world or {}).get("webhook_secret", "")
        try:
            wid = signature.verify(secret, headers, body, self.settings.signature_max_age_s)
        except signature.SignatureError as e:
            self._log_event(product_id, headers.get("webhook-id", ""), None, None, "rejected", None, time.time())
            return 401, {"error": "unauthorized", "reason": str(e)}
        try:
            event = json.loads(body)
        except ValueError:
            self._log_event(product_id, wid, None, None, "rejected", None, time.time())
            return 400, {"error": "body is not JSON"}
        return await self.handle_event(product_id, wid, event)

    async def handle_event(self, product_id: str, wid: str, event: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Steps 2 and 3 of handle_webhook, for an event already checked (HTTPS) or unsigned (relay)."""
        received = time.time()
        etype = event.get("type")
        field_name = EVENT_ID_FIELD.get(etype or "")
        eid = str((event.get("data") or {}).get(field_name)) if field_name else None
        # Event ids are numbered per run (ap_1, ap_2 ...; rf_1 ...), so the same id comes back in every run.
        # Halden run 2: approvals ap_1 to ap_4 were answered "duplicate" because run 1 had used those ids, and
        # never reached the app, so no approved refund was paid. The key is now scoped to the product, and the
        # product id already carries the run (…-622281).
        keys = [f"wh:{product_id}:{wid}"] + ([f"event:{product_id}:{etype}:{eid}"] if eid else [])
        if any(self.store.seen_answer(k) for k in keys):
            self._log_event(product_id, wid, etype, eid, "duplicate", None, received)
            return 200, {"ok": True, "duplicate": True}
        try:
            answer, version = await self.traffic.forward(product_id, event, timeout_s=WEBHOOK_APP_TIMEOUT_S,
                                                        path="/webhook")
        except Exception as e:
            self._log_event(product_id, wid, etype, eid, "app_error", None, received)
            return 503, {"error": "app could not take the event", "reason": f"{type(e).__name__}"}
        for k in keys:
            self.store.save_answer(k, 200, json.dumps(answer).encode())
        self._log_event(product_id, wid, etype, eid, "forwarded", version, received)
        return 200, {"ok": True}

    def _log_event(self, product_id: str, wid: str, etype: str | None, eid: str | None, outcome: str,
                   version: str | None, received: float) -> None:
        self.records.webhook(self._run_id_for(product_id), webhook_id=wid, product_id=product_id, event_type=etype,
                             event_id=eid, outcome=outcome, served_by_version=version, received_at=received,
                             answered_at=time.time())

    # ------------------------------------------------------------------ used by the relay
    async def call_tool(self, name: str, args: dict[str, Any], deadline_s: float | None = None) -> dict[str, Any]:
        """Run one of the four contract tools without HTTP (the relay hands us calls as items)."""
        if name == "describe":
            return self._describe()
        if name == "submit_order":
            o = {k: args.get(k) for k in ("order_id", "run_id", "kind", "product_id", "client_name",
                                          "request_text", "world", "virtual_now", "model_gateway")}
            return await self.submit_order(o)
        if name == "order_status":
            return self.order_status(args["order_id"])
        if name == "deliver":
            return await self.deliver({"product_id": args["product_id"], "request_id": args["request_id"],
                                       "kind": args.get("kind"), "virtual_now": args.get("virtual_now"),
                                       "payload": args.get("payload") or {}}, deadline_s=deadline_s)
        raise ValueError(f"unknown tool {name}")

    def product_for_run(self, run_id: str) -> str | None:
        """The product a run's first order created (relay webhook items carry the run id)."""
        with self.store._lock:
            r = self.store._db.execute("SELECT product_id FROM orders WHERE run_id=? ORDER BY created_at LIMIT 1",
                                       (run_id,)).fetchone()
        return r["product_id"] if r else None

    def only_live_product(self) -> str | None:
        """If exactly one product has a live version, its id (for relay webhooks that do not name one)."""
        with self.store._lock:
            rows = self.store._db.execute("SELECT DISTINCT product_id FROM versions WHERE state='live'").fetchall()
        return rows[0]["product_id"] if len(rows) == 1 else None

    def _world_for(self, product_id: str) -> dict[str, Any] | None:
        """The world of the product's most recent order (a change order brings fresh secrets)."""
        with self.store._lock:
            r = self.store._db.execute(
                "SELECT world_json FROM orders WHERE product_id=? ORDER BY created_at DESC LIMIT 1",
                (product_id,)).fetchone()
        return json.loads(r["world_json"]) if r and r["world_json"] else None

    # ------------------------------------------------------------------ ASGI app
    def asgi_app(self) -> ASGIApp:
        inner = self.mcp.streamable_http_app(
            json_response=True,
            stateless_http=True,
            # Host checks are for servers on a browser's localhost; ours sits behind a tunnel and checks signatures instead.
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        return SignatureMiddleware(inner, self.settings, self.store, on_webhook=self.handle_webhook)


def _product_id_for(client_name: str, order_id: str, run_id: str | None = None) -> str:
    """One product per order per run: a new run of the same scenario builds a new product (its own repo,
    app data and deliveries), so nothing from an earlier run leaks into it."""
    import re
    slug = re.sub(r"[^a-z0-9]+", "-", client_name.lower()).strip("-")[:40] or "product"
    run = re.sub(r"[^a-z0-9]", "", (run_id or "").lower())[-6:]
    return f"{slug}-{order_id[-8:]}" + (f"-{run}" if run else "")


def _still_open(world: dict[str, Any]) -> bool:
    """A run's world can be used until expires_at. No expiry given: treat it as open."""
    from datetime import datetime, timezone
    exp = world.get("expires_at")
    if not world.get("mcp_url"):
        return False
    if not exp:
        return True
    try:
        t = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
    except ValueError:
        return True
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t > datetime.now(timezone.utc)
