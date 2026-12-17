"""Tests for the front door, the exactly-once rule and the blue-green switch.

Each test names the brief requirement it covers.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from harness import signature
from tests.conftest import SECRET, echo_command, echo_env, running_frontdoor

WORLD = {"mcp_url": "http://127.0.0.1:9/mcp", "factory_token": "f", "app_token": "a", "webhook_secret": "whsec_d2g=",
         "inbound_url": "http://127.0.0.1:9/inbound", "inbound_secret": "whsec_aW4=", "expires_at": "2026-12-14T23:00:00Z"}


def run(coro):
    return asyncio.run(coro)


# ---------- signature.py (contract: Standard Webhooks, webhook-id / -timestamp / -signature) ----------

def test_signature_accepts_a_good_call():
    body = b'{"x":1}'
    h = signature.sign(SECRET, body, msg_id="msg_1")
    assert signature.verify(SECRET, h, body) == "msg_1"


def test_signature_matches_the_standard_webhooks_example():
    # Published example from the Standard Webhooks spec, checked so we sign exactly like Sim Hours.
    secret = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
    body = b'{"test": 2432232314}'
    h = {"webhook-id": "msg_p5jXN8AQM9LWM0D4loKWxJek", "webhook-timestamp": "1614265330",
         "webhook-signature": "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="}
    assert signature.verify(secret, h, body, now=1614265330) == "msg_p5jXN8AQM9LWM0D4loKWxJek"


@pytest.mark.parametrize("case", ["wrong_secret", "tampered_body", "old", "future", "missing"])
def test_signature_refuses_bad_calls(case):
    body = b'{"x":1}'
    h, check_body = signature.sign(SECRET, body), body
    if case == "wrong_secret":
        h = signature.sign("whsec_" + "QUFBQUFBQUFBQUFBQUFBQQ==", body)
    elif case == "tampered_body":
        check_body = b'{"x":2}'
    elif case == "old":
        h = signature.sign(SECRET, body, ts=int(time.time()) - 301)
    elif case == "future":
        h = signature.sign(SECRET, body, ts=int(time.time()) + 301)
    elif case == "missing":
        h.pop("webhook-signature")
    with pytest.raises(signature.SignatureError):
        signature.verify(SECRET, h, check_body)


def test_same_webhook_id_is_answered_once(tmp_path):
    """Never act twice on one webhook-id: the retry gets the saved answer and submit_order runs once."""
    calls = []

    async def counting(order):
        calls.append(order["order_id"])

    async def go():
        async with running_frontdoor(tmp_path, pipeline=counting) as (door, c):
            await c.call("describe")  # initialize
            req = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                   "params": {"name": "submit_order", "arguments": {
                       "order_id": "O-WH", "kind": "new_product", "client_name": "Halden Trail",
                       "request_text": "x", "world": WORLD, "virtual_now": "2026-11-20T09:00:00Z"}}}
            r1 = await c.raw(req, msg_id="msg_same")
            r2 = await c.raw(req, msg_id="msg_same")
            assert r1.status_code == r2.status_code == 200
            assert r1.content == r2.content
            await asyncio.sleep(0.3)
            assert calls == ["O-WH"]
    run(go())


# ---------- the four contract tools ----------

def test_unsigned_and_wrongly_signed_calls_get_401(tmp_path):
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            r = await c.raw({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}, sign=False)
            assert r.status_code == 401
            r = await c.raw({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}, secret="wrong")
            assert r.status_code == 401
    run(go())


def test_describe_answers_within_5s_with_contract_fields(tmp_path):
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            t0 = time.monotonic()
            d = await c.call("describe")
            assert time.monotonic() - t0 < 5
            for k in ("contract_version", "name", "version", "repo_url", "harnesses", "models"):
                assert k in d
            assert d["contract_version"] == "1"
            tools = await c.rpc("tools/list", {})
            assert {t["name"] for t in tools["tools"]} == {"describe", "submit_order", "order_status", "deliver"}
    run(go())


def test_submit_order_same_order_id_twice_is_one_order(tmp_path):
    calls = []
    holder = {}

    async def pipeline(order):
        calls.append(order["order_id"])
        holder["door"].store.set_order_state(order["order_id"], "live", stage="test")

    async def go():
        async with running_frontdoor(tmp_path, pipeline=pipeline) as (door, c):
            holder["door"] = door
            args = {"order_id": "o-1", "run_id": "r-1", "kind": "new_product", "client_name": "Halden Trail",
                    "request_text": "refund desk", "world": WORLD, "virtual_now": "2026-12-14T09:00:00Z"}
            t0 = time.monotonic()
            a = await c.call("submit_order", args)
            assert time.monotonic() - t0 < 10
            b = await c.call("submit_order", args)
            assert a["accepted"] and b["accepted"] and a["product_id"] == b["product_id"]
            await asyncio.sleep(0.3)
            st = await c.call("order_status", {"order_id": "o-1"})
            assert st["state"] == "live"
            assert calls == ["o-1"]
    run(go())


# ---------- deliver: exactly once and versions ----------

async def _deploy_echo(door, tmp: Path, version: str, delay: float = 0.0):
    door.store.ensure_product("p1", "test")
    await door.traffic.start_version("p1", version, tmp, echo_command(), echo_env(tmp / "counts.jsonl", delay))


def _counts(tmp: Path) -> list[dict]:
    f = tmp / "counts.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def test_same_request_id_twice_returns_first_result_and_changes_nothing(tmp_path):
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            await _deploy_echo(door, tmp_path, "v1")
            await door.traffic.make_live("p1", "v1")
            args = {"product_id": "p1", "request_id": "req-1", "kind": "ticket.created",
                    "virtual_now": "2026-12-14T09:00:00Z", "payload": {"ticket_id": "T1"}}
            first = await c.call("deliver", args)
            second = await c.call("deliver", args)
            assert first == second
            assert first["served_by_version"] == "v1" and first["status"] == "handled"
            assert [x["request_id"] for x in _counts(tmp_path)] == ["req-1"]
    run(go())


def test_two_copies_arriving_at_once_reach_the_app_once(tmp_path):
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            await _deploy_echo(door, tmp_path, "v1", delay=1.0)
            await door.traffic.make_live("p1", "v1")
            args = {"product_id": "p1", "request_id": "req-dup", "kind": "approval.decided",
                    "virtual_now": "2026-12-14T09:00:00Z", "payload": {"event_id": "E1"}}
            a, b = await asyncio.gather(c.call("deliver", args), c.call("deliver", args))
            assert a == b
            assert len(_counts(tmp_path)) == 1
    run(go())


def test_slow_app_answers_deferred_then_the_retry_gets_the_real_answer(tmp_path):
    async def go():
        async with running_frontdoor(tmp_path, deadline_s=7.0) as (door, c):  # budget = 2 s
            await _deploy_echo(door, tmp_path, "v1", delay=3.0)
            await door.traffic.make_live("p1", "v1")
            args = {"product_id": "p1", "request_id": "req-slow", "kind": "ticket.created",
                    "virtual_now": "2026-12-14T09:00:00Z", "payload": {}}
            first = await c.call("deliver", args)
            assert first["status"] == "deferred"
            await asyncio.sleep(2.0)
            retry = await c.call("deliver", args)
            assert retry["status"] == "handled" and retry["served_by_version"] == "v1"
            assert len(_counts(tmp_path)) == 1
    run(go())


def test_blue_green_switch_keeps_serving_and_attributes_versions(tmp_path):
    """Item 8: a change goes live with traffic running; no delivery is dropped; each is attributed."""
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            await _deploy_echo(door, tmp_path, "v1", delay=0.3)
            await door.traffic.make_live("p1", "v1")
            results = []

            async def traffic():
                for i in range(40):
                    args = {"product_id": "p1", "request_id": f"bg-{i}", "kind": "ticket.created",
                            "virtual_now": "2026-12-14T09:00:00Z", "payload": {}}
                    results.append(await c.call("deliver", args))
                    await asyncio.sleep(0.05)

            async def change():
                await asyncio.sleep(1.0)
                await _deploy_echo(door, tmp_path, "v2", delay=0.3)   # starts beside v1
                await door.traffic.make_live("p1", "v2")               # switch once healthy

            await asyncio.gather(traffic(), change())
            assert len(results) == 40
            assert all(r["status"] == "handled" for r in results)
            versions = [r["served_by_version"] for r in results]
            assert versions[0] == "v1" and versions[-1] == "v2"
            # once v2 is live, nothing goes back to v1
            assert versions == sorted(versions)
            # every delivery reached the app exactly once
            assert sorted(x["request_id"] for x in _counts(tmp_path)) == sorted(f"bg-{i}" for i in range(40))
            # the old version is stopped after draining
            await asyncio.sleep(1.0)
            assert door.store.get_version("p1", "v1")["state"] == "retired"
    run(go())


def test_deliveries_are_written_to_the_records(tmp_path):
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            door.store.add_order({"order_id": "o-9", "run_id": "run-9", "kind": "new_product", "product_id": "p1",
                                  "client_name": "t", "request_text": "", "world": WORLD})
            await _deploy_echo(door, tmp_path, "v1")
            await door.traffic.make_live("p1", "v1")
            args = {"product_id": "p1", "request_id": "rec-1", "kind": "ticket.created",
                    "virtual_now": "2026-12-14T09:00:00Z", "payload": {}}
            await c.call("deliver", args)
            await c.call("deliver", args)
        lines = [json.loads(x) for x in (tmp_path / "records" / "deliveries" / "run-9.jsonl").read_text().splitlines()]
        assert [l["repeat"] for l in lines] == [False, True]
        assert all(l["served_by_version"] == "v1" and l["request_id"] == "rec-1" for l in lines)
    run(go())


# ---------- C2: web brief contract details ----------

def test_order_status_release_is_the_version_string(tmp_path):
    holder = {}

    async def marked(order):
        holder["store"].set_order_state(order["order_id"], "live", stage="deploy", note="ok",
                                   release={"version": "1.0.0", "commit_sha": "abc"})

    async def go():
        async with running_frontdoor(tmp_path, pipeline=marked) as (door, c):
            holder["store"] = door.store
            await c.call("submit_order", {"order_id": "O-REL", "kind": "new_product", "client_name": "Halden Trail",
                                          "request_text": "x", "world": WORLD})
            await asyncio.sleep(0.3)
            st = await c.call("order_status", {"order_id": "O-REL"})
            assert st["state"] == "live" and st["release"] == "1.0.0"
    run(go())


def test_deliver_summary_is_capped_at_2000_chars():
    from harness.frontdoor import FrontDoor
    a = FrontDoor._answer({"request_id": "r"}, "handled", "1.0.0", "x" * 5000)
    assert len(a["summary"]) == 2000


# ---------- C3: webhooks to the product (approval.decided, refund.settled) ----------

def test_webhook_reaches_the_app_once_and_bad_signatures_are_refused(tmp_path):
    """Web brief: events go to the release's webhook_url, signed with world.webhook_secret; they may come
    twice (same or new webhook-id) or out of order; answer 2xx within 10 s; act once."""
    import httpx

    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            door.store.add_order({"order_id": "O-WH2", "kind": "new_product", "product_id": "p1",
                                  "client_name": "test", "world": WORLD})
            await _deploy_echo(door, tmp_path, "v1")
            await door.traffic.make_live("p1", "v1")
            url = c.url.replace("/mcp", "/webhooks/p1")
            secret = WORLD["webhook_secret"]

            def event(etype, **data):
                return json.dumps({"type": etype, "timestamp": "2026-12-14T09:05:00Z", "data": data}).encode()

            async with httpx.AsyncClient() as h:
                async def post(body, headers):
                    return await h.post(url, content=body, headers={"content-type": "application/json", **headers})

                appr = event("approval.decided", approval_id="A-1", subject="T-E2", amount=420.0,
                             decision="approved", by="tomas")
                r1 = await post(appr, signature.sign(secret, appr, msg_id="wh-1"))
                r2 = await post(appr, signature.sign(secret, appr, msg_id="wh-1"))      # same webhook-id again
                r3 = await post(appr, signature.sign(secret, appr, msg_id="wh-2"))      # same event, new id
                refund = event("refund.settled", refund_id="R-9", order_id="HT-1002", amount=420.0, status="settled")
                r4 = await post(refund, signature.sign(secret, refund, msg_id="wh-3"))
                bad = await post(refund, signature.sign("whsec_QUFBQQ==", refund, msg_id="wh-4"))
            assert [r.status_code for r in (r1, r2, r3, r4)] == [200, 200, 200, 200]
            assert r2.json().get("duplicate") and r3.json().get("duplicate")
            assert bad.status_code == 401
            events = [x for x in _counts(tmp_path) if "event" in x]
            assert [e["event"] for e in events] == ["approval.decided", "refund.settled"]
            lines = (tmp_path / "records" / "webhooks").glob("*.jsonl")
            outcomes = [json.loads(x)["outcome"] for f in lines for x in f.read_text().splitlines()]
            assert sorted(outcomes) == sorted(["forwarded", "duplicate", "duplicate", "forwarded", "rejected"])
    run(go())


# ---------- Sim Hours Check contract (16 Dec run: 3 rules failed, fixed here) ----------

def test_contract_check_rules_that_failed_on_16_dec(tmp_path):
    """output_schema (order_status has no nulls), deliver answers with no live app (no tool error),
    and the same order twice gives exactly the same answer."""
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            args = {"order_id": "O-CC", "kind": "new_product", "client_name": "Contract Check",
                    "request_text": "x", "world": {**WORLD, "mcp_url": "synthetic"}, "run_id": "r"}
            a = await c.call("submit_order", args)
            b = await c.call("submit_order", args)
            assert a == b
            st = await c.call("order_status", {"order_id": "O-CC"})
            assert None not in st.values()
            unknown = await c.call("order_status", {"order_id": "nope"})
            assert None not in unknown.values()
            d = {"product_id": "no-such-product", "request_id": "cc-1", "kind": "ticket.created",
                 "virtual_now": "2026-12-14T09:00:00Z", "payload": {"ticket_id": "T1", "order_id": "O1"}}
            r1 = await c.call("deliver", d)
            r2 = await c.call("deliver", d)
            assert r1 == r2 and r1["status"] == "rejected" and None not in r1.values()
    run(go())


def test_same_event_id_in_a_new_run_reaches_its_app(tmp_path):
    """Halden run 2: ap_1..ap_4 were dropped as duplicates because run 1 had used the same ids.
    The same approval id for another product (another run) must reach that product's app; a true
    duplicate for the same product must still not."""
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            got = []

            async def forward(product_id, event, timeout_s=None, path=None):
                got.append((product_id, event["data"]["approval_id"]))
                return {"ok": True}, "1.0.0"

            door.traffic.forward = forward
            ev = {"type": "approval.decided", "data": {"approval_id": "ap_1", "decision": "approved"}}
            assert (await door.handle_event("halden--run1", "relay-a", ev))[1] == {"ok": True}
            assert (await door.handle_event("halden--run1", "relay-b", ev))[1].get("duplicate")
            assert (await door.handle_event("halden--run2", "relay-c", ev))[1] == {"ok": True}
            assert got == [("halden--run1", "ap_1"), ("halden--run2", "ap_1")]
    run(go())


def test_a_long_deadline_still_answers_deferred_early(tmp_path, monkeypatch):
    """Halden run 4: tickets answered after 43-78 s were late although the relay said 120 s. The front door now
    answers "deferred" after ANSWER_WITHIN_S whatever the deadline says, and the work still finishes once."""
    from harness import frontdoor
    monkeypatch.setattr(frontdoor, "ANSWER_WITHIN_S", 1.0)

    async def go():
        async with running_frontdoor(tmp_path, deadline_s=120.0) as (door, c):
            await _deploy_echo(door, tmp_path, "v1", delay=3.0)
            await door.traffic.make_live("p1", "v1")
            args = {"product_id": "p1", "request_id": "req-long", "kind": "ticket.created",
                    "virtual_now": "2026-12-14T09:00:00Z", "payload": {}}
            t0 = time.monotonic()
            first = await c.call("deliver", args)
            assert first["status"] == "deferred" and time.monotonic() - t0 < 2.5
            await asyncio.sleep(3.0)
            again = await c.call("deliver", args)
            assert again["status"] == "handled"
            assert len(_counts(tmp_path)) == 1          # the app worked on it once
    run(go())
