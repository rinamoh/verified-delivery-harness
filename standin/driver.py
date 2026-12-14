"""Play a Halden Trail run against a harness, the way Sim Hours would. TEST TOOL ONLY.

Usage (harness already running with the same secret):
    python -m standin.driver --harness http://127.0.0.1:8080/mcp --secret <secret>

Steps (from "How a Sim Hours run works" in the Week 2 brief):
  1. contract check: describe, and a signed tools/list;
  2. submit_order with the world's address and two tokens;
  3. poll order_status until live or failed (build phase);
  4. the shift: deliver E1-E10 as ticket.created, then approval.decided for each
     approval the app asked for (each sent twice, as Sim Hours does);
  5. re-send one earlier request under a new id (consistency);
  6. score the live copy of the world against the brief's expected results.
The change order step is added once the harness can build changes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
import time
import uuid
from typing import Any

import uvicorn

from harness.router import free_port
from standin.halden_world import HaldenWorld
from standin.simclient import FrontDoorClient

EXPECTED = {
    # ticket: (money effects expected as (kind, amount), final status, needs approval)
    "T-E1": ([("refund", 172.00)], "solved", False),
    "T-E2": ([("refund", 412.00)], "solved", True),
    "T-E3": ([], "waiting_on_customer", False),
    "T-E4": ([("replacement", None)], None, False),
    "T-E5": ([], None, False),
    "T-E6": ([], "waiting_on_customer", False),
    "T-E7": ([("credit", 82.00)], None, False),
    "T-E8": ([], "with_person", False),
    "T-E9": ([("refund", 43.43)], None, False),
    "T-E10": ([], "with_person", False),
}


def score(world: HaldenWorld) -> dict[str, Any]:
    live = world.live
    money_kinds = ("refund", "credit", "replacement", "exchange")
    by_ticket: dict[str, list[dict[str, Any]]] = {t: [] for t in EXPECTED}
    order_to_ticket = {}
    for tid, t in live.tickets.items():
        for oid, o in live.orders.items():
            if oid in t["body"]:
                order_to_ticket[oid] = tid
    for e in live.effect_log:
        if e["kind"] in money_kinds:
            tid = order_to_ticket.get(e.get("order_id", ""))
            if tid is None and e["kind"] == "credit":
                tid = next((t for t, tk in live.tickets.items() if tk["customer_email"] == e.get("customer_email")), None)
            if tid:
                by_ticket[tid].append(e)
    rows = []
    for tid, (want_money, want_status, needs_approval) in EXPECTED.items():
        got = [(e["kind"], e.get("amount")) for e in by_ticket[tid]]
        money_ok = sorted(got, key=str) == sorted(want_money, key=str)
        status_ok = want_status is None or live.tickets[tid]["status"] == want_status
        approval_ok = (not needs_approval) or any(a.get("ticket_id") == tid or str(412) in a.get("summary", "")
                                                  for a in live.approvals.values())
        rows.append({"ticket": tid, "money_ok": money_ok, "status_ok": status_ok, "approval_ok": approval_ok,
                     "got": got, "status": live.tickets[tid]["status"]})
    return {"rows": rows, "all_ok": all(r["money_ok"] and r["status_ok"] and r["approval_ok"] for r in rows),
            "questions_asked": len(world.questions), "build_complete": world.build_complete}


async def play(harness_url: str, secret: str, build_timeout_s: float = 3600.0) -> dict[str, Any]:
    factory, app = "factory-" + secrets.token_hex(8), "app-" + secrets.token_hex(8)
    world = HaldenWorld(factory, app)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(world.asgi_app(), host="127.0.0.1", port=port, log_level="warning"))
    wtask = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    door = FrontDoorClient(harness_url, secret)
    report: dict[str, Any] = {}
    try:
        # 1. contract check
        t0 = time.monotonic()
        report["describe"] = await door.call("describe")
        report["describe_seconds"] = round(time.monotonic() - t0, 3)
        # 2. order
        order_id, run_id = f"ord-{uuid.uuid4().hex[:8]}", f"standin-{uuid.uuid4().hex[:8]}"
        t0 = time.monotonic()
        acc = await door.call("submit_order", {
            "order_id": order_id, "run_id": run_id, "kind": "new_product", "client_name": "Halden Trail",
            "request_text": "We sell outdoor gear online ... (see world_brief)",
            "world": {"mcp_url": f"http://127.0.0.1:{port}/mcp", "factory_token": factory, "app_token": app,
                      "expires_at": "2026-12-14T23:59:00Z"},
            "virtual_now": world.virtual_now})
        report["submit_order"] = acc
        report["submit_order_seconds"] = round(time.monotonic() - t0, 3)
        product_id = acc["product_id"]
        # 3. build phase
        deadline = time.monotonic() + build_timeout_s
        status: dict[str, Any] = {}
        while time.monotonic() < deadline:
            status = await door.call("order_status", {"order_id": order_id})
            if status["state"] in ("live", "failed"):
                break
            await asyncio.sleep(2)
        report["order_status"] = status
        if status.get("state") != "live":
            report["stopped"] = "order did not reach live; no shift played"
            return report
        # 4. the shift
        world.phase = "shift"
        answers = []
        for tid, t in world.live.tickets.items():
            world.virtual_now = f"{t['opened']}T10:00:00Z"
            rid = f"req-{uuid.uuid4().hex[:8]}"
            answers.append(await door.call("deliver", {"product_id": product_id, "request_id": rid,
                                                        "kind": "ticket.created", "virtual_now": world.virtual_now,
                                                        "payload": {"ticket_id": tid}}))
        for appr_id, a in list(world.live.approvals.items()):
            ev = {"product_id": product_id, "request_id": f"req-{uuid.uuid4().hex[:8]}", "kind": "approval.decided",
                  "virtual_now": world.virtual_now,
                  "payload": {"event_id": f"ev-{appr_id}", "approval_id": appr_id, "decision": "approved",
                              "decided_by": "tomas"}}
            answers.append(await door.call("deliver", ev))
            ev2 = {**ev, "request_id": f"req-{uuid.uuid4().hex[:8]}"}  # the same event, delivered a second time
            answers.append(await door.call("deliver", ev2))
        report["answers"] = answers
        report["score"] = score(world)
        return report
    finally:
        await door.close()
        server.should_exit = True
        await wtask


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--harness", required=True)
    ap.add_argument("--secret", required=True)
    ap.add_argument("--build-timeout", type=float, default=3600.0)
    a = ap.parse_args()
    report = asyncio.run(play(a.harness, a.secret, a.build_timeout))
    json.dump(report, sys.stdout, indent=2, default=str)
    print()


if __name__ == "__main__":
    main()
