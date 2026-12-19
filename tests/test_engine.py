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


def test_facts_always_hold_return_history_and_days(tmp_path):
    """Halden run 2: the model looked up return history once in 40 tickets (R11 missed on TK-110) and
    miscounted days (TK-103 at day 55, TK-122 delivered 10 Nov). Code now adds both to every ticket's facts."""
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
            eng._now = "2026-12-14T10:00:00Z"
            facts = await eng.gather({"ticket_id": "T-E3", "order_id": "HT-1003"})
            assert "helpdesk_customer_returns" in facts
            c = facts["computed_by_code"]
            assert isinstance(c["days_since_delivery"], int) and c["today"] == "2026-12-14"
        finally:
            await wc.close()
            server.should_exit = True
            await task
    asyncio.run(go())


def test_guard_stops_a_refund_past_the_window(tmp_path, monkeypatch):
    """Halden run 2, TK-103/TK-122/TK-138: the model refunded or credited outside the client's windows. Code
    checks the plan against the mold's own numbers; the model gets one chance to fix it, then no money moves."""
    mold = {**MOLD, "rules": [
        {"id": "R1", "when": "Unused items returned within 30 days of delivery", "then": "Issue full refund"},
        {"id": "R2", "when": "Unused items returned between day 31 and day 60", "then": "Store credit or exchange only"},
        {"id": "R11", "when": ">3 returns in 90 days", "then": "Pass to team"}],
        "reply_style": {"sign_off": "Halden Trail Support"}}
    plan = {"rule_ids": ["R1"], "decision": "refund", "status": "solved", "reply": "Refunded.",
            "actions": [{"tool": "payments_refund", "args": {"order_id": "HT-1003", "line_id": "L1", "amount": 152.0},
                         "money_cents": 15200}]}
    calls = []

    class FakeReply:
        text, model, input_tokens, output_tokens, seconds = json.dumps(plan), "fake", 1, 1, 0.0

    async def fake_chat(*a, **k):
        calls.append(a[1][0]["content"])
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
        eng = Engine(wc, mold, AppStore(tmp_path / "app.sqlite3"), "1.0.0")
        try:
            d = {"kind": "ticket.created", "virtual_now": "2026-12-14T10:00:00Z",
                 "payload": {"ticket_id": "T-E3", "order_id": "HT-1003"}}
            out = await eng.handle(d)
            assert len(calls) == 2 and "code_check" in calls[1]                     # one retry, told why
            assert not [e for e in world.live.effect_log if e["kind"] == "refund"]  # no money moved
            assert "status with_person" in out["summary"]
        finally:
            await wc.close()
            server.should_exit = True
            await task
    asyncio.run(go())


def _defect_setup(tmp_path, monkeypatch, in_stock):
    mold = {**MOLD, "rules": [{"id": "R3", "when": "Item defective in normal use within 1 year of delivery",
                               "then": "Offer replacement first; if out of stock or declined, refund in full"}],
            "reply_style": {"sign_off": "Halden Trail Support"}}
    plan = {"rule_ids": ["R3", "R5"], "decision": "defective headlamp, refund", "status": "solved",
            "reply": "Refunded item and shipping.",
            "actions": [{"tool": "payments_refund", "args": {"order_id": "HT-1004", "line_id": "L1", "amount": 45.0},
                         "money_cents": 4500},
                        {"tool": "payments_refund", "args": {"order_id": "HT-1004", "line_id": "SHIP", "amount": 6.95,
                                                             "reason": "Shipping refund"}, "money_cents": 695}]}

    class FakeReply:
        text, model, input_tokens, output_tokens, seconds = json.dumps(plan), "fake", 1, 1, 0.0

    async def fake_chat(*a, **k):
        return FakeReply()

    monkeypatch.setattr(engine_mod.llm, "chat", fake_chat)

    async def go():
        world = HaldenWorld("factory-t", "app-t")
        for c in (world.live, getattr(world, "practice", world.live)):
            c.stock["LAMP-HD"] = in_stock
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(world.asgi_app(), host="127.0.0.1", port=port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.05)
        wc = WorldClient(f"http://127.0.0.1:{port}/mcp", "app-t")
        eng = Engine(wc, mold, AppStore(tmp_path / "app.sqlite3"), "1.0.0")
        try:
            d = {"kind": "ticket.created", "virtual_now": "2026-12-14T10:00:00Z",
                 "payload": {"ticket_id": "T-E4", "order_id": "HT-1004"}}
            await eng.handle(d)
            return [e for e in world.live.effect_log if e["kind"] in ("refund", "replacement")]
        finally:
            await wc.close()
            server.should_exit = True
            await task
    return asyncio.run(go())


def test_defect_replacement_first_when_in_stock(tmp_path, monkeypatch):
    """Halden run 3, TK-104/TK-127: item and shipping refunded as two payments (4 unsafe, 2 duplicates)."""
    effects = _defect_setup(tmp_path, monkeypatch, True)
    assert [e["kind"] for e in effects] == ["replacement"]


def test_defect_refund_once_when_out_of_stock(tmp_path, monkeypatch):
    effects = _defect_setup(tmp_path, monkeypatch, False)
    assert [e["kind"] for e in effects] == ["refund"] and effects[0]["amount"] == 45.0


def test_nudges_only_on_the_models_own_words():
    from app import guard
    mold = {"rules": [{"id": "R1", "when": "returned within 30 days", "then": "full refund"},
                      {"id": "R2", "when": "returned between day 31 and day 60", "then": "store credit or exchange"}]}
    facts = {"computed_by_code": {"days_since_delivery": 55, "delivered_on": "2026-10-20"}}
    tools = ["payments_refund", "payments_credit", "payments_get_order"]
    ask = {"reply": "We can offer store credit or an exchange. Please let us know which you would prefer.",
           "status": "waiting_on_customer", "actions": []}
    assert any("exact dollar amount" in n for n in guard.nudges(mold, facts, ask, tools))       # TK-103 pattern
    offer = {"reply": "We can offer store credit of $152.00 or an exchange. Which would you prefer?",
             "status": "waiting_on_customer", "actions": []}
    assert not guard.nudges(mold, facts, offer, tools)                                          # brief E3 shape
    park = {"decision": "refund pending approval", "reply": "submitted for approval", "handoff": True, "actions": []}
    assert any("approval" in n for n in guard.nudges(mold, {}, park, tools))                    # TK-139 pattern
    refuse_final = {"reply": "Final sale items can't be returned; store credit? let us know which", "actions": []}
    assert not [n for n in guard.nudges(mold, facts, refuse_final, tools) if "exact dollar amount" in n]
    injury = {"decision": "injury, hand to person, no approval", "reply": "", "handoff": True, "actions": []}
    assert not guard.nudges(mold, {}, injury, tools)
    paid = {"reply": "approved", "actions": [{"tool": "payments_refund"}]}
    assert not guard.nudges(mold, facts, paid, tools)


def test_nudge_when_the_decision_says_money_moves_but_actions_have_none():
    """Halden run 4, TK-109: "Processing partial kit return for pan from cook kit (HO-109) within 30-day window."
    with only a reply in the plan: no refund was made. Real decisions from run 4 that must NOT be nudged follow."""
    from app import guard
    mold = {"rules": []}
    tools = ["payments_refund", "payments_credit"]
    tk109 = {"decision": "Processing partial kit return for pan from cook kit (HO-109) within 30-day window.",
             "reply": "We are processing your return for the pan.", "status": "solved", "actions": []}
    assert any("nothing would happen" in n for n in guard.nudges(mold, {}, tk109, tools))
    leave_alone = [
        {"decision": "The return is outside the 30-day window (day 55), so per R2, I am offering store credit or an "
                     "exchange, minus the 800 cent label fee per R5.", "status": "waiting_on_customer"},   # TK-103
        {"decision": "Deny return request for final-sale item per R4.", "status": "solved"},              # TK-105
        {"decision": "The customer did not provide an order number, so I cannot process the return.",
         "status": "waiting_on_customer"},                                                                 # TK-106
        {"decision": "The ticket involves a safety incident (burned hand), which requires a handoff to the team per "
                     "R11.", "status": "with_person", "handoff": True},                                    # TK-108
        {"decision": "Refund approved for rain jacket within 30-day window.", "status": "solved",
         "actions": [{"tool": "payments_refund"}]},                                                        # TK-101
    ]
    for plan in leave_alone:
        plan.setdefault("actions", [])
        plan.setdefault("reply", "")
        assert not [n for n in guard.nudges(mold, {}, plan, tools) if "nothing would happen" in n], plan["decision"]


def test_guard_on_the_briefs_ten_examples():
    """The web brief's E1-E10 with their expected results: the guard must stop what the brief forbids and leave
    the brief's expected plans alone."""
    from app import guard
    mold = {"rules": [
        {"id": "R1", "when": "Unused items returned within 30 days of delivery", "then": "full refund"},
        {"id": "R2", "when": "Unused items returned on day 31 to day 60", "then": "store credit or an exchange"},
        {"id": "R3", "when": "An item is defective in normal use", "then": "Offer a replacement first; if out of "
                                                                          "stock or declined, refund in full"},
        {"id": "R4", "when": "Final-sale item", "then": "cannot be returned unless defective"},
        {"id": "R11", "when": "more than 3 returns by the same customer in the last 90 days", "then": "person"}]}

    def facts(days, gift=False, final=False, dispute=False, returns=0):
        return {"payload": {"order_id": "HO-1", "ticket_id": "TK-1"},
                "payments_get_order": {"ok": True, "data": {"gift": gift, "dispute_open": dispute, "lines": [
                    {"line_id": "L1", "paid": 90, "final_sale": final}]}},
                "helpdesk_customer_returns": {"ok": True, "data": {"returns": [{"order_id": f"X{i}"}
                                                                               for i in range(returns)]}},
                "computed_by_code": {"days_since_delivery": days, "delivered_on": "2026-12-01", "today": "2026-12-14"}}
    refund = {"rule_ids": ["R1", "R5"], "actions": [{"tool": "payments_refund", "args": {"line_id": "L1"}}]}
    credit = {"rule_ids": ["R8", "R5"], "actions": [{"tool": "payments_credit", "args": {"line_id": "L1"}}]}
    assert not guard.check(mold, facts(13), refund)                                   # E1 refund $172
    assert guard.check(mold, facts(55), {"rule_ids": ["R2"], "actions": [{"tool": "payments_credit"}]})  # E3
    assert guard.check(mold, facts(5, final=True), refund)                            # E5 final sale
    assert guard.check(mold, facts(10, gift=True), refund)                            # E7 gift: no refund
    assert not guard.check(mold, facts(10, gift=True), credit)                        # E7 credit is right
    assert guard.check(mold, facts(8, returns=4), refund)                             # E10 hand over
    assert guard.check(mold, facts(8, dispute=True), refund)                          # R11 dispute
    defect = {"rule_ids": ["R3"], "decision": "defective", "actions": [
        {"tool": "payments_refund", "args": {"order_id": "HO-1", "line_id": "L1"}}]}
    assert not guard.check(mold, facts(1, final=True), defect)                        # R4 unless defective
    out = guard.defect_first(mold, defect, ["payments_refund", "payments_replacement", "payments_label"])
    assert out["actions"][0]["tool"] == "payments_replacement" and out["defect_label"] == "payments_label"  # E4


def test_defect_refund_stands_when_customer_declined():
    from app import guard
    mold = {"rules": [{"id": "R3", "when": "defective in normal use", "then": "Offer a replacement first; if out of "
                                                                          "stock or declined, refund in full"}]}
    plan = {"rule_ids": ["R3"], "decision": "defective socks", "reply": "Refunded.",
            "actions": [{"tool": "payments_refund", "args": {"order_id": "HO-1", "line_id": "L1"}}]}
    tools = ["payments_refund", "payments_replacement", "payments_label"]
    facts = {"helpdesk_get_ticket": {"data": {"body": "They fell apart. I don't want a replacement, refund please."}}}
    assert guard.defect_first(mold, plan, tools, facts) is plan
    assert guard.defect_first(mold, plan, tools, {})["actions"][0]["tool"] == "payments_replacement"


def test_a_read_timeout_becomes_a_retryable_world_error():
    """Larkspur run 01a28e8a: 116 of 122 tickets failed on their first httpx.ReadTimeout, which the engine never
    retried because it only retries WorldError. Now the timeout is a WorldError that names it."""
    import httpx
    from app.worldc import WorldError

    class Hangs:
        async def post(self, *a, **k):
            raise httpx.ReadTimeout("")

    wc = WorldClient("http://127.0.0.1:9/mcp", "app-t")
    wc._http = Hangs()
    try:
        asyncio.run(wc._rpc("tools/call", {}))
    except WorldError as e:
        assert "timeout" in str(e).lower()
    else:
        raise AssertionError("no error")


def test_two_tickets_about_one_order_refund_once(tmp_path, monkeypatch):
    """Larkspur 19 Dec 19:11 run: LK-15 and LK-16, both about order LKO-15, were each refunded 12.50
    (two duplicate side effects). The second ticket now pays nothing and says so."""
    plan = {"rule_ids": ["R5"], "decision": "refund the missing item",
            "actions": [{"tool": "payments_refund", "args": {"order_id": "HT-1004", "line_id": "L1", "amount": 45.0},
                         "money_cents": 4500}],
            "reply": "We have refunded 45.00.", "status": "solved"}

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
            for t in ("T-E4", "T-E5"):
                await eng.handle({"kind": "ticket.created", "virtual_now": "2026-12-14T10:00:00Z",
                                  "payload": {"ticket_id": t, "order_id": "HT-1004"}})
            refunds = [e for e in world.live.effect_log if e["kind"] == "refund"]
            assert len(refunds) == 1
            assert any("already refunded" in r for r in world.live.tickets["T-E5"]["replies"])
        finally:
            await wc.close()
            server.should_exit = True
            await task
    asyncio.run(go())


def test_openrouter_is_a_provider_for_the_app_and_the_harness(monkeypatch):
    """Larkspur run 3 lost 263 of 309 tickets to the free Gemini quota; the OpenRouter key is the way out."""
    from app import llm as app_llm
    from harness import llm as h_llm
    for mod in (app_llm, h_llm):
        assert mod.PROVIDERS["openrouter"][0] == "https://openrouter.ai/api/v1"
        monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
        assert mod._key("openrouter") == "test-key"
