"""The relay transport (web brief, 15 Dec): the harness calls out to Sim Hours, so no public address is needed.

How it works, in plain words: instead of Sim Hours phoning us, we keep checking a mailbox.
Each worker loops:
  1. endpoint_inbox_next(wait_s=25)  -> the next item, or nothing after up to 25 s
  2. endpoint_inbox_ack(message_id)  -> claim it (an item not acked is offered again after 30 s)
  3. handle it by kind:
       call     -> one of our four tools (describe, submit_order, order_status, deliver)
       health   -> describe
       webhook  -> an event for a product (approval.decided, refund.settled), same handler as HTTPS
       probe    -> a liveness check, answered {"ok": true}
  4. endpoint_reply(message_id, output)  or  endpoint_reply(message_id, error)
Nothing is signed over the relay (the relay key in the Authorization header proves who we are).
At most 4 polls may wait at once; we run 3 workers so one slot stays free.

What the brief does not spell out is the exact field names inside an item. So the parser below
accepts the likely shapes, and every item we cannot read is written to relay/unknown.jsonl
(and the relay's own tool list to relay/tools.json at start-up), so the first real connection
shows us the real shape. Check those two files after the first Check health.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from .world import WorldClient, WorldError

log = logging.getLogger("vdh.relay")

WORKERS = 3          # the relay allows at most 4 waiting polls
WAIT_S = 25          # the longest wait the relay allows
IN_FLIGHT = 24       # items served at once; Halden sends about 40 tickets in 20 minutes, with 120 s deadlines
OUTPUT_MAX_BYTES = 64 * 1024
LOG_FIRST_ITEMS = 50   # how many raw items (tokens hidden) to keep in relay/items.jsonl
SECRET_KEYS = {"factory_token", "app_token", "webhook_secret", "inbound_secret", "token", "authorization",
               "api_key", "relay_key"}
TOOLS = ("describe", "submit_order", "order_status", "deliver")


class Relay:
    def __init__(self, relay_url: str, relay_key: str, door: Any, workers: int = WORKERS, wait_s: int = WAIT_S):
        self.wait_s = wait_s
        self.relay_url = relay_url
        self.relay_key = relay_key
        self.door = door                      # FrontDoor
        self.workers = workers
        self._stop = asyncio.Event()
        self.handled = 0
        self._logged = 0
        self._slots = asyncio.Semaphore(IN_FLIGHT)   # items being served at once (polling never waits on them)
        self._tasks: set[asyncio.Task] = set()
        self._reply_lock = asyncio.Lock()             # replies from slow items go out one at a time

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        clients = [WorldClient(self.relay_url, self.relay_key, timeout_s=self.wait_s + 15) for _ in range(self.workers)]
        try:
            await self._save_tool_list(clients[0])
            await asyncio.gather(*(self._worker(i, c) for i, c in enumerate(clients)))
        finally:
            for c in clients:
                await c.close()

    async def _save_tool_list(self, client: WorldClient) -> None:
        try:
            await client._ensure_init()
            tools = await client._rpc("tools/list", {})
            self._write("tools.json", tools, append=False)
        except WorldError as e:
            log.warning("relay tools/list failed: %s", e)

    async def _worker(self, n: int, client: WorldClient) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                item = await client.call("endpoint_inbox_next", {"wait_s": self.wait_s})
                backoff = 1.0
            except Exception as e:  # network trouble: wait a little longer each time, never give up
                log.warning("relay worker %d: inbox_next failed: %s", n, e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
                continue
            item = _unwrap_item(item)
            if not item:
                continue
            if self._logged < LOG_FIRST_ITEMS:  # the first items, tokens hidden, so we can see the real layout
                self._logged += 1
                self._write("items.jsonl", {"at": time.time(), "item": redact(item)})
            msg_id = item.get("message_id") or item.get("id")
            if not msg_id:
                self._write("unknown.jsonl", {"at": time.time(), "reason": "no message_id", "item": item})
                continue
            try:
                await client.call("endpoint_inbox_ack", {"message_id": msg_id})
            except Exception as e:
                log.warning("relay worker %d: ack %s failed: %s", n, msg_id, e)
                continue  # it will be offered again after 30 s
            # Serve the item in its own task and go straight back to polling. Before 16 Dec the worker waited
            # here: three slow deliveries held all three workers, and a change order (10 s deadline) was not
            # picked up in time (practice run 4: "check-change-1 endpoint timeout").
            # Quick items (health, describe, order_status, submit_order) are answered right here, exactly as
            # in the version that passed Check contract 9/9. Only deliveries and webhooks, which can take
            # a minute, go to their own task, and their replies are sent one at a time, so we never have
            # more than 4 requests open to the relay (3 workers + 1 reply).
            if _slow(item):
                await self._slots.acquire()
                task = asyncio.create_task(self._serve(n, client, msg_id, item, slow=True))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
            else:
                await self._serve(n, client, msg_id, item, slow=False)

    async def _serve(self, n: int, client: WorldClient, msg_id: str, item: dict[str, Any], slow: bool) -> None:
        try:
            output, error = await self.handle(item)
            args: dict[str, Any] = {"message_id": msg_id}
            if error is not None:
                # The relay wants error as an object with a code (Factory contract guide).
                args["error"] = {"code": _code(error), "message": error[:500]}
            else:
                args["output"] = _fit(output)
            try:
                if slow:
                    async with self._reply_lock:
                        await client.call("endpoint_reply", args)
                else:
                    await client.call("endpoint_reply", args)
                self.handled += 1
            except Exception as e:
                log.warning("relay worker %d: reply %s failed: %s", n, msg_id, e)
        finally:
            if slow:
                self._slots.release()

    # ------------------------------------------------------------------ one item
    async def handle(self, item: dict[str, Any]) -> tuple[Any, str | None]:
        """Returns (output, None) or (None, error message)."""
        msg_id = str(item.get("message_id") or item.get("id"))
        saved = self.door.store.seen_answer(f"relay:{msg_id}")
        if saved is not None:  # offered again after we answered: same answer, nothing done twice
            return json.loads(saved[1]), None
        kind = item.get("kind")
        try:
            if kind == "probe":
                out: Any = {"ok": True}
            elif kind == "health":
                out = await self.door.call_tool("describe", {})
            elif kind == "call":
                tool, args = _tool_and_args(item)
                if tool not in TOOLS:
                    self._write("unknown.jsonl", {"at": time.time(), "reason": "unknown call", "item": item})
                    return None, f"unknown tool {tool!r}"
                left = _allowed_seconds(item)
                out = await self.door.call_tool(tool, args, deadline_s=left)
            elif kind == "webhook":
                product_id, event = _webhook_parts(item)
                if product_id is None and item.get("run_id"):
                    product_id = self.door.product_for_run(str(item["run_id"]))
                if product_id is None:
                    product_id = self.door.only_live_product()
                if product_id is None:
                    self._write("unknown.jsonl", {"at": time.time(), "reason": "webhook without product", "item": item})
                    return None, "cannot tell which product the event is for"
                status, out = await self.door.handle_event(product_id, f"relay-{msg_id}", event)
                if status >= 300:
                    return None, out.get("error", f"status {status}")
            else:
                self._write("unknown.jsonl", {"at": time.time(), "reason": f"unknown kind {kind!r}", "item": item})
                return None, f"unknown kind {kind!r}"
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"[:500]
        if not _is_deferred(out):
            self.door.store.save_answer(f"relay:{msg_id}", 200, json.dumps(out).encode())
        return out, None

    def _write(self, name: str, obj: Any, append: bool = True) -> None:
        d = self.door.records.root / "relay"
        d.mkdir(parents=True, exist_ok=True)
        if append:
            with (d / name).open("a", encoding="utf-8") as f:
                f.write(json.dumps(obj, default=str) + "\n")
        else:
            (d / name).write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def _slow(item: dict[str, Any]) -> bool:
    """Deliveries and webhooks can take up to a minute; everything else is answered in milliseconds."""
    if item.get("kind") == "webhook":
        return True
    if item.get("kind") == "call":
        tool, _ = _tool_and_args(item)
        return tool == "deliver"
    return False


# ---------------------------------------------------------------------- parsing (tolerant on purpose)
def _unwrap_item(res: Any) -> dict[str, Any] | None:
    """endpoint_inbox_next may answer the item itself, {"item": {...}}, or nothing."""
    if not isinstance(res, dict) or not res:
        return None
    if isinstance(res.get("item"), dict):
        return res["item"]
    if res.get("item") is None and "item" in res:
        return None
    return res


def _payload(item: dict[str, Any]) -> Any:
    for k in ("args", "input", "payload", "body", "request", "params"):
        if k in item:
            v = item[k]
            if isinstance(v, str):
                try:
                    return json.loads(v)
                except ValueError:
                    return v
            return v
    return {}


def _tool_and_args(item: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """A call names one of our tools. Accepts {tool|name, arguments|args|input} on the item or in its
    payload, or an MCP/JSON-RPC tools/call request."""
    for src in (item, _payload(item)):
        if not isinstance(src, dict):
            continue
        if src.get("method") == "tools/call" and isinstance(src.get("params"), dict):
            src = src["params"]
        tool = src.get("tool") or src.get("name")
        if tool in TOOLS:
            args = src.get("arguments") or src.get("args") or src.get("input") or {}
            return tool, args if isinstance(args, dict) else {}
    return None, {}


def _webhook_parts(item: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    p = _payload(item)
    event = p if isinstance(p, dict) and "type" in p else (p.get("event") if isinstance(p, dict) else None) or {}
    product_id = item.get("product_id") or (p.get("product_id") if isinstance(p, dict) else None)
    return product_id, event


def redact(obj: Any) -> Any:
    """A copy with every secret value replaced by "<hidden>" (tokens, webhook secrets)."""
    if isinstance(obj, dict):
        return {k: ("<hidden>" if k.lower() in SECRET_KEYS and v else redact(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


def _code(error: str) -> str:
    """A short machine-readable code for the relay's error object."""
    e = error.lower()
    if e.startswith("unknown tool"):
        return "unknown_tool"
    if e.startswith("unknown kind"):
        return "unknown_kind"
    if "product" in e:
        return "unknown_product"
    return "handler_error"


def _allowed_seconds(item: dict[str, Any]) -> float | None:
    """How long Sim Hours gives this item: deadline minus sent time, both from Sim Hours' own clock,
    so a laptop clock that is a little off does not shrink or stretch the budget."""
    from datetime import datetime
    dl, sent = item.get("deadline_ms"), item.get("sent_wall_ms")
    if sent is None and item.get("sent_at"):
        try:
            sent = datetime.fromisoformat(str(item["sent_at"]).replace("Z", "+00:00")).timestamp() * 1000
        except ValueError:
            sent = None
    if isinstance(dl, (int, float)) and isinstance(sent, (int, float)) and dl > sent:
        return max(5.0, (dl - sent) / 1000)
    return None


def _is_deferred(out: Any) -> bool:
    return isinstance(out, dict) and out.get("status") == "deferred"


def _fit(output: Any) -> Any:
    """Output may be at most 64 KiB. A deliver summary is already capped at 2,000 characters,
    so this only guards against surprises."""
    data = json.dumps(output, default=str)
    if len(data.encode()) <= OUTPUT_MAX_BYTES:
        return output
    return {"error": "output too large", "truncated": data[: OUTPUT_MAX_BYTES // 2]}
