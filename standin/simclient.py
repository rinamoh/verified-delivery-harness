"""Calls a harness front door the way Sim Hours does: JSON-RPC over HTTP, signed with Standard Webhooks headers.

TEST TOOL ONLY. This is our own stand-in for Sim Hours, written from the
contract in the Week 2 brief, so the harness can be tested before Sim Hours
turns harness registration on. It is never evidence for a submission.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import httpx

from harness import signature

PROTOCOL_VERSION = "2025-06-18"


class FrontDoorClient:
    def __init__(self, url: str, secret: str, timeout_s: float = 180.0):
        self.url = url
        self.secret = secret
        self._ids = itertools.count(1)
        self._http = httpx.AsyncClient(timeout=timeout_s)
        self._init = False

    async def close(self) -> None:
        await self._http.aclose()

    async def raw(self, obj: dict[str, Any], sign: bool = True, secret: str | None = None,
                  msg_id: str | None = None, ts: int | None = None) -> httpx.Response:
        body = json.dumps(obj).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "Mcp-Protocol-Version": PROTOCOL_VERSION}
        if sign:
            s = secret or self.secret
            headers.update(signature.sign(s, body, msg_id=msg_id, ts=ts))
        return await self._http.post(self.url, content=body, headers=headers)

    async def rpc(self, method: str, params: dict[str, Any]) -> Any:
        r = await self.raw({"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params})
        r.raise_for_status()
        msg = r.json()
        if "error" in msg:
            raise RuntimeError(msg["error"])
        return msg["result"]

    async def call(self, tool: str, args: dict[str, Any] | None = None) -> Any:
        if not self._init:
            await self.rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                          "clientInfo": {"name": "simhours-standin", "version": "0"}})
            self._init = True
        res = await self.rpc("tools/call", {"name": tool, "arguments": args or {}})
        if res.get("isError"):
            raise RuntimeError("".join(c.get("text", "") for c in res.get("content", [])))
        return res.get("structuredContent") or json.loads(res["content"][0]["text"])
