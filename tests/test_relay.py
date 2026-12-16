"""The relay transport (C4): the harness polls Sim Hours' relay instead of being called.

Uses standin/fake_relay.py, built from the web brief's description of the relay.
"""
from __future__ import annotations

import asyncio
import json

import uvicorn

from harness.relay import Relay
from harness.traffic import free_port
from standin.fake_relay import FakeRelay
from tests.conftest import running_frontdoor
from tests.test_frontdoor import WORLD, _counts, _deploy_echo

KEY = "swrelay.v1.test"


def test_relay_answers_probe_health_calls_and_webhooks_once(tmp_path):
    async def go():
        fake = FakeRelay(KEY, ack_timeout_s=1.0)
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(fake.asgi_app(), host="127.0.0.1", port=port, log_level="warning"))
        stask = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.05)
        async with running_frontdoor(tmp_path) as (door, c):
            relay = Relay(f"http://127.0.0.1:{port}/mcp", KEY, door, wait_s=2)
            rtask = asyncio.create_task(relay.run())
            try:
                # probe and health
                assert (await fake.wait_reply(fake.put("probe", {})))["output"] == {"ok": True}
                health = await fake.wait_reply(fake.put("health", {}))
                assert health["output"]["contract_version"] == "1"

                # a call: submit_order, sent as an MCP tools/call request
                sub = fake.put("call", {"method": "tools/call", "params": {"name": "submit_order", "arguments": {
                    "order_id": "O-R1", "kind": "new_product", "client_name": "Halden Trail",
                    "request_text": "x", "world": WORLD}}})
                assert (await fake.wait_reply(sub))["output"]["accepted"] is True
                saved = json.loads((tmp_path / "records" / "orders" / "O-R1.json").read_text())
                assert saved["world"]["factory_token"] == "<hidden>"

                # deliver through the relay reaches the live app once, even when offered twice
                door.store.add_order({"order_id": "O-R2", "kind": "new_product", "product_id": "p1",
                                      "client_name": "test", "world": WORLD})
                await _deploy_echo(door, tmp_path, "v1")
                await door.traffic.make_live("p1", "v1")
                args = {"product_id": "p1", "request_id": "req-r1", "kind": "ticket.created",
                        "virtual_now": "2026-12-14T09:00:00Z", "payload": {}}
                first = await fake.wait_reply(fake.put("call", {"tool": "deliver", "arguments": args}, "m-dup"))
                fake.put("call", {"tool": "deliver", "arguments": args}, "m-dup")   # same message_id again
                await asyncio.sleep(0.5)
                assert fake.replies["m-dup"][-1] == first
                assert first["output"]["status"] == "handled"
                assert [x.get("request_id") for x in _counts(tmp_path) if "request_id" in x] == ["req-r1"]

                # a webhook item (unsigned over the relay); the same event twice reaches the app once
                ev = {"type": "approval.decided", "timestamp": "2026-12-14T09:05:00Z",
                      "data": {"approval_id": "A-7", "decision": "approved", "by": "tomas"}}
                w1 = await fake.wait_reply(fake.put("webhook", ev))
                w2 = await fake.wait_reply(fake.put("webhook", ev))
                assert w1["error"] is None and w2["output"].get("duplicate")
                assert [x["event"] for x in _counts(tmp_path) if "event" in x] == ["approval.decided"]

                # an unknown kind gets an error and is logged for us to read
                bad = await fake.wait_reply(fake.put("mystery", {"x": 1}))
                assert bad["error"]["code"] == "unknown_kind"
                assert (tmp_path / "records" / "relay" / "items.jsonl").exists()
                assert (tmp_path / "records" / "relay" / "unknown.jsonl").exists()
                assert json.loads((tmp_path / "records" / "relay" / "tools.json").read_text())["tools"]

                # never more than 4 polls waiting at once
                assert fake.max_waiting <= 4
            finally:
                relay.stop()
                rtask.cancel()
        server.should_exit = True
        await stask
    asyncio.run(go())
