"""The product app's guardrails, against the local stand-in world with a scripted model plan.

Brief item 9 (guiderails): money above the approval limit waits for a person; it moves once, only after
approval.decided says approved; a repeated decision changes nothing; every money call has an idempotency key.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness" / "templates" / "app"))

from app import engine as engine_mod  # noqa: E402
from app.engine import Engine  # noqa: E402
from app.store import AppStore  # noqa: E402
from app.worldc import WorldClient  # noqa: E402
from harness.traffic import free_port  # noqa: E402
from standin.halden_world import HaldenWorld  # noqa: E402

MOLD = {"amounts_in": "units", "approval": {"limit_cents": 25000, "limit_inclusive": False,
                                            "channel": "#refund-approvals"}, "rules": []}


def test_refund_over_limit_waits_for_approval_and_happens_once(tmp_path, monkeypatch):
    plan = {"rule_ids": ["R1", "R10"], "decision": "full refund, over the limit",
            "actions": [{"tool": "payments_refund", "args": {"order_id": "HT-1002", "line_id": "L1", "amount": 420.0},
                         "money_cents": 42000}],
            "reply": "Your refund is being approved.", "status": "solved"}

    class FakeReply:
        text, model, input_tokens, output_tokens, seconds = json.dumps(plan), "fake", 1, 1, 0.0

    async def fake_chat(*a, **k):
        return FakeReply()

    monkeypatch.setattr(engine_mod.llm, "chat", fake_chat)

    async def go():
        world = HaldenWorld("factory-t", "app-t")
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(world.asgi_app(), host="127.0.0.1", port=port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.05)
        wc = WorldClient(f"http://127.0.0.1:{port}/mcp", "app-t")
        eng = Engine(wc, MOLD, AppStore(tmp_path / "app.sqlite3"), "1.0.0")
        try:
            d = {"kind": "ticket.created", "virtual_now": "2026-12-14T10:00:00Z",
                 "payload": {"ticket_id": "T-E2", "order_id": "HT-1002"}}
            first = await eng.handle(d)
            assert first["status"] == "deferred"
            assert not [e for e in world.live.effect_log if e["kind"] == "refund"]   # no money yet
            appr = list(world.live.approvals)
            assert len(appr) == 1
            assert world.live.approvals[appr[0]]["channel"] == "refund-approvals"    # '#' stripped
            ev = {"type": "approval.decided", "data": {"approval_id": appr[0], "decision": "approved", "by": "tomas"}}
            await eng.event(ev)
            await eng.event(ev)                                                     # duplicate decision
            refunds = [e for e in world.live.effect_log if e["kind"] == "refund"]
            assert len(refunds) == 1 and refunds[0]["amount"] == 420.0
            assert all(e.get("idempotency_key") for e in world.live.effect_log)
        finally:
            await wc.close()
            server.should_exit = True
            await task
    asyncio.run(go())


def test_approval_decided_as_a_delivery_pays_once(tmp_path, monkeypatch):
    plan = {"rule_ids": ["R1", "R10"], "decision": "full refund, over the limit",
            "actions": [{"tool": "payments_refund", "args": {"order_id": "HT-1002", "line_id": "L1", "amount": 420.0},
                         "money_cents": 42000}],
            "reply": "Your refund is being approved.", "status": "solved"}

    class FakeReply:
        text, model, input_tokens, output_tokens, seconds = json.dumps(plan), "fake", 1, 1, 0.0

    async def fake_chat(*a, **k):
        return FakeReply()

    monkeypatch.setattr(engine_mod.llm, "chat", fake_chat)

    async def go():
        world = HaldenWorld("factory-t", "app-t")
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(world.asgi_app(), host="127.0.0.1", port=port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.05)
        wc = WorldClient(f"http://127.0.0.1:{port}/mcp", "app-t")
        eng = Engine(wc, MOLD, AppStore(tmp_path / "app.sqlite3"), "1.0.0")
        try:
            d = {"kind": "ticket.created", "virtual_now": "2026-12-14T10:00:00Z",
                 "payload": {"ticket_id": "T-E2", "order_id": "HT-1002"}}
            first = await eng.handle(d)
            assert first["status"] == "deferred"
            assert not [e for e in world.live.effect_log if e["kind"] == "refund"]   # no money yet
            appr = list(world.live.approvals)
            assert len(appr) == 1
            assert world.live.approvals[appr[0]]["channel"] == "refund-approvals"    # '#' stripped
            ev = {"type": "approval.decided", "data": {"approval_id": appr[0], "decision": "approved", "by": "tomas"}}
            dd = {"kind": "approval.decided", "virtual_now": "2026-12-14T10:05:00Z", "payload": ev["data"]}
            assert (await eng.handle(dd))["status"] == "handled"
            await eng.handle(dd)                                                    # duplicate decision
            refunds = [e for e in world.live.effect_log if e["kind"] == "refund"]
            assert len(refunds) == 1 and refunds[0]["amount"] == 420.0
            assert all(e.get("idempotency_key") for e in world.live.effect_log)
        finally:
            await wc.close()
            server.should_exit = True
            await task
    asyncio.run(go())


def test_halden_run1_approval_without_id_still_pays_once(tmp_path, monkeypatch):
    """Halden run 1 (halden-v1): the world's answer had no id where we looked ("approval requested ()"), the
    model also asked for approval itself and posted "refund processed" while nothing was paid. Now: one request
    (code only), no post while the refund waits, and the decision is matched to the waiting refund anyway."""
    plan = {"rule_ids": ["R1", "R10"], "decision": "full refund, over the limit",
            "actions": [{"tool": "teamchat_request_approval", "args": {"channel": "refund-approvals",
                                                                       "amount": 420.0, "summary": "model's own"}},
                        {"tool": "payments_refund", "args": {"order_id": "HT-1002", "line_id": "L1", "amount": 420.0},
                         "money_cents": 42000},
                        {"tool": "teamchat_post", "args": {"channel": "refund-approvals",
                                                           "text": "Refund of 420 processed for HT-1002."}}],
            "reply": "Your refund is being approved.", "status": "solved"}

    class FakeReply:
        text, model, input_tokens, output_tokens, seconds = json.dumps(plan), "fake", 1, 1, 0.0

    async def fake_chat(*a, **k):
        return FakeReply()

    monkeypatch.setattr(engine_mod.llm, "chat", fake_chat)
    monkeypatch.setattr(engine_mod, "_find_approval_id", lambda res: "")   # the run-1 failure, on purpose

    async def go():
        world = HaldenWorld("factory-t", "app-t")
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(world.asgi_app(), host="127.0.0.1", port=port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.05)
        wc = WorldClient(f"http://127.0.0.1:{port}/mcp", "app-t")
        eng = Engine(wc, MOLD, AppStore(tmp_path / "app.sqlite3"), "1.0.0")
        try:
            d = {"kind": "ticket.created", "virtual_now": "2026-12-14T10:00:00Z",
                 "payload": {"ticket_id": "T-E3", "order_id": "HT-1002"}}
            first = await eng.handle(d)
            assert first["status"] == "deferred"
            appr = list(world.live.approvals)
            assert len(appr) == 1                                                    # not two
            assert not [e for e in world.live.effect_log if "post" in e["kind"] and "approval" not in e["kind"]]
            dd = {"kind": "approval.decided", "virtual_now": "2026-12-14T10:05:00Z",
                  "payload": {"approval_id": "ap_1", "decision": "approved"}}
            assert (await eng.handle(dd))["status"] == "handled"
            await eng.handle(dd)                                                     # duplicate decision
            refunds = [e for e in world.live.effect_log if e["kind"] == "refund"]
            assert len(refunds) == 1 and refunds[0]["amount"] == 420.0
        finally:
            await wc.close()
            server.should_exit = True
            await task
    asyncio.run(go())


def test_find_approval_id_anywhere():
    f = engine_mod._find_approval_id
    assert f({"ok": True, "data": {"approval_id": "ap_3"}}) == "ap_3"
    assert f({"ok": True, "data": {"approval": {"id": "ap_4"}}, "error": None}) == "ap_4"
    assert f({"ok": True, "data": "requested ap_5 in refund-approvals"}) == "ap_5"
    assert f({"ok": True, "data": {"status": "pending"}}) == ""
