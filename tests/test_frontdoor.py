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

WORLD = {"mcp_url": "http://127.0.0.1:9/mcp", "factory_token": "f", "app_token": "a", "expires_at": "2026-12-14T23:00:00Z"}


def run(coro):
    return asyncio.run(coro)


# ---------- signature.py (contract: Authorization + X-SimHours-Signature) ----------

def test_signature_accepts_a_good_call():
    body = b'{"x":1}'
    signature.verify(SECRET, f"Bearer {SECRET}", signature.sign(SECRET, body), body)


@pytest.mark.parametrize("case", ["bad_token", "tampered_body", "old", "missing"])
def test_signature_refuses_bad_calls(case):
    body = b'{"x":1}'
    auth, sig, check_body = f"Bearer {SECRET}", signature.sign(SECRET, body), body
    if case == "bad_token":
        auth = "Bearer nope"
    elif case == "tampered_body":
        check_body = b'{"x":2}'
    elif case == "old":
        sig = signature.sign(SECRET, body, t=int(time.time()) - 3600)
    elif case == "missing":
        sig = None
    with pytest.raises(signature.SignatureError):
        signature.verify(SECRET, auth, sig, check_body)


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
    await door.router.start_version("p1", version, tmp, echo_command(), echo_env(tmp / "counts.jsonl", delay))


def _counts(tmp: Path) -> list[dict]:
    f = tmp / "counts.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def test_same_request_id_twice_returns_first_result_and_changes_nothing(tmp_path):
    async def go():
        async with running_frontdoor(tmp_path) as (door, c):
            await _deploy_echo(door, tmp_path, "v1")
            await door.router.make_live("p1", "v1")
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
            await door.router.make_live("p1", "v1")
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
            await door.router.make_live("p1", "v1")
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
            await door.router.make_live("p1", "v1")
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
                await door.router.make_live("p1", "v2")               # switch once healthy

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
            await door.router.make_live("p1", "v1")
            args = {"product_id": "p1", "request_id": "rec-1", "kind": "ticket.created",
                    "virtual_now": "2026-12-14T09:00:00Z", "payload": {}}
            await c.call("deliver", args)
            await c.call("deliver", args)
        lines = [json.loads(x) for x in (tmp_path / "records" / "deliveries" / "run-9.jsonl").read_text().splitlines()]
        assert [l["repeat"] for l in lines] == [False, True]
        assert all(l["served_by_version"] == "v1" and l["request_id"] == "rec-1" for l in lines)
    run(go())
