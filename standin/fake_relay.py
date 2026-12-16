"""A stand-in for the Sim Hours relay MCP server (/api/mcp/relay). TEST TOOL ONLY.

Built from the web brief's description: endpoint_inbox_next (wait_s 0-25), endpoint_inbox_ack,
endpoint_reply (message_id, output object or error {"code": ...}),
with the outputs the Factory contract guide lists ({"acked": bool}, {"status": "accepted" | "duplicate"}). Items are {message_id, kind, input}. The real field
names inside an item are not in the brief; relay.py accepts several shapes and logs what it cannot read.
An item that is not acked within ack_timeout_s is offered again with the same message_id.
"""

from __future__ import annotations

import asyncio
import contextvars
import time
import uuid
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import Receive, Scope, Send

_AUTH: contextvars.ContextVar[str | None] = contextvars.ContextVar("auth", default=None)


class FakeRelay:
    def __init__(self, key: str, ack_timeout_s: float = 30.0):
        self.key = key
        self.ack_timeout_s = ack_timeout_s
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.unacked: dict[str, tuple[float, dict[str, Any]]] = {}
        self.replies: dict[str, list[dict[str, Any]]] = {}
        self.max_waiting = 0
        self._waiting = 0
        self.mcp = MCPServer(name="fake-relay")
        self._register()

    def put(self, kind: str, input: Any, message_id: str | None = None) -> str:
        mid = message_id or f"m-{uuid.uuid4().hex[:8]}"
        self.queue.put_nowait({"message_id": mid, "kind": kind, "input": input})
        return mid

    async def wait_reply(self, mid: str, timeout_s: float = 20.0) -> dict[str, Any]:
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            if self.replies.get(mid):
                return self.replies[mid][-1]
            await asyncio.sleep(0.05)
        raise TimeoutError(f"no reply for {mid}")

    def _check(self) -> None:
        if _AUTH.get() != f"Bearer {self.key}":
            raise PermissionError("bad relay key")

    def _register(self) -> None:
        m = self.mcp

        @m.tool(structured_output=True)
        async def endpoint_inbox_next(wait_s: int = 0) -> dict[str, Any]:
            self._check()
            now = time.monotonic()
            for mid, (at, item) in list(self.unacked.items()):
                if now - at > self.ack_timeout_s:          # not acked in time: offer again, same id
                    del self.unacked[mid]
                    self.queue.put_nowait(item)
            self._waiting += 1
            self.max_waiting = max(self.max_waiting, self._waiting)
            try:
                item = await asyncio.wait_for(self.queue.get(), timeout=max(0, min(wait_s, 25)) or 0.01)
            except asyncio.TimeoutError:
                return {"item": None}
            finally:
                self._waiting -= 1
            self.unacked[item["message_id"]] = (time.monotonic(), item)
            return {"item": item}

        @m.tool(structured_output=True)
        def endpoint_inbox_ack(message_id: str) -> dict[str, Any]:
            self._check()
            return {"acked": self.unacked.pop(message_id, None) is not None}

        @m.tool(structured_output=True)
        def endpoint_reply(message_id: str, output: dict[str, Any] | None = None,
                           error: dict[str, Any] | None = None) -> dict[str, Any]:
            self._check()
            dup = bool(self.replies.get(message_id))
            self.replies.setdefault(message_id, []).append({"output": output, "error": error})
            return {"status": "duplicate" if dup else "accepted"}

    def asgi_app(self):
        inner = self.mcp.streamable_http_app(json_response=True, stateless_http=True,
                                             transport_security=TransportSecuritySettings(
                                                 enable_dns_rebinding_protection=False))

        async def app(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
                tok = _AUTH.set(headers.get("authorization"))
                try:
                    return await inner(scope, receive, send)
                finally:
                    _AUTH.reset(tok)
            return await inner(scope, receive, send)
        return app
