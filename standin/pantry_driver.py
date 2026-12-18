"""Play the pretend PantryLoop shift against a harness. TEST TOOL ONLY (see standin/pantry_world.py).

Steps, as in standin/driver.py: contract check, submit_order, build, the 26 shift deliveries in order (tickets
and scheduled jobs), the change order after R-13 while traffic goes on, one exact repeat of a request id, one
help desk 503, then approval decisions. The score compares the live copy with the ChatGPT answer key, which is a
set of clues: a "miss" here is something to look at, not a proven fault.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import secrets
import sys
import time
import uuid
from typing import Any

import httpx
import uvicorn

from harness import signature
from harness.traffic import free_port
from standin.pantry_world import DATA, STREET_RE, PantryWorld
from standin.simclient import FrontDoorClient

MONEY = ("refund", "credit")


def score(world: PantryWorld, answers: dict[str, Any]) -> dict[str, Any]:
    live = world.live
    return score_effects(live.effect_log, world.questions, [a for t, a in live.calls if t == "orders_search"])


def score_effects(effects: list[dict[str, Any]], questions: list[dict[str, Any]],
                  searched: list[Any]) -> dict[str, Any]:
    """Each action is matched to a delivery by the ticket, order and subscription it names, not by the clock:
    the app may answer "deferred" and finish after the next delivery has arrived (practice run, 18 Dec).
    A repeat of an earlier ticket (R-21, R-22) is scored only on doing nothing twice; scheduled jobs by clock."""
    orders = {o["id"]: o for o in DATA["orders"]}
    seen_tickets: set[str] = set()
    rows = []
    for s in DATA["shift"]:
        rid, p, want = s["request_id"], s["payload"], s["expected"]
        tid, oid = p.get("ticket_id"), p.get("order_id")
        sid = (orders.get(oid or "") or {}).get("subscription_id")
        problems: list[str] = []
        if tid and tid in seen_tickets:
            rows.append({"request_id": rid, "ok": True, "problems": [], "rules": want["rule_ids"],
                         "note": "repeat: checked by duplicate_money"})
            continue
        if tid:
            seen_tickets.add(tid)
            ids = {x for x in (tid, oid, sid) if x}
            eff = [e for e in effects if ids & {str(e.get(k)) for k in ("ticket_id", "order_id", "subscription_id")}
                   or (e["kind"] in ("post", "approval_request")
                       and any(i in (e.get("text", "") + e.get("summary", "")) for i in ids))]
        else:
            nxt = [x["virtual_now"] for x in DATA["shift"] if x["virtual_now"] > s["virtual_now"]]
            eff = [e for e in effects if s["virtual_now"] <= e["virtual_now"] < (min(nxt) if nxt else "9999")
                   and e["kind"] in ("post", "credit", "refund", "packing_report_filed")]
        money = sorted((e["kind"], e.get("amount_cents")) for e in eff if e["kind"] in MONEY)
        want_money = sorted((m["action"], m["cents"]) for m in want["money"])
        subs = sorted(e["kind"][4:] for e in eff if e["kind"].startswith("sub_"))
        want_sub = [] if want["subscription_change"] == "none" else [want["subscription_change"]]
        posts = sorted({e["channel"] for e in eff if e["kind"] == "post"})
        approvals = [e for e in eff if e["kind"] == "approval_request"]
        status = next((e["status"] for e in reversed(eff) if e["kind"] == "status"), None)
        if money != want_money:
            problems.append(f"money {money} want {want_money}")
        if subs != want_sub:
            problems.append(f"subscription {subs} want {want_sub}")
        if tid and bool(approvals) != bool(want["needs_approval"]):
            problems.append(f"approval asked={bool(approvals)} want {want['needs_approval']}")
        if want["posts"] and not set(want["posts"]) <= set(posts):
            problems.append(f"posts {posts} want {want['posts']}")
        if tid and status != want["status"]:
            problems.append(f"status {status} want {want['status']}")
        leaks = [e["channel"] for e in eff if e["kind"] == "post" and STREET_RE.search(e.get("text", ""))]
        if leaks:
            problems.append(f"street address posted in {leaks}")
        rows.append({"request_id": rid, "ok": not problems, "problems": problems, "rules": want["rule_ids"]})
    heard = sorted({r for q in questions for r in q.get("rules", [])})
    return {"rows": rows, "passed": sum(r["ok"] for r in rows), "of": len(rows),
            "questions_asked": len(questions), "hidden_rules_heard": heard,
            "hidden_rules_missed": sorted({k[:3] for p in DATA["people"] for k in p["knows"]} - set(heard)),
            "orders_search_calls": searched, "duplicate_money": _dupes_of(effects)}


def _dupes_of(effects: list[dict[str, Any]]) -> list[str]:
    seen, out = set(), []
    for e in effects:
        if e["kind"] in MONEY:
            k = (e["kind"], e.get("order_id"), e.get("amount_cents"))
            if k in seen:
                out.append(str(k))
            seen.add(k)
    return out


async def play(harness_url: str, secret: str, build_timeout_s: float = 3600.0) -> dict[str, Any]:
    factory, app = "factory-" + secrets.token_hex(8), "app-" + secrets.token_hex(8)
    webhook_secret = "whsec_" + base64.b64encode(secrets.token_bytes(24)).decode()
    world = PantryWorld(factory, app)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(world.asgi_app(), host="127.0.0.1", port=port, log_level="warning"))
    wtask = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    door = FrontDoorClient(harness_url, secret)
    w = {"mcp_url": f"http://127.0.0.1:{port}/mcp", "factory_token": factory, "app_token": app,
         "webhook_secret": webhook_secret, "inbound_url": f"http://127.0.0.1:{port}/inbound",
         "inbound_secret": webhook_secret, "expires_at": "2026-12-31T23:59:00Z"}
    report: dict[str, Any] = {}
    try:
        report["describe"] = await door.call("describe")
        order_id, run_id = f"ord-{uuid.uuid4().hex[:8]}", f"pantry-{uuid.uuid4().hex[:8]}"
        acc = await door.call("submit_order", {"order_id": order_id, "run_id": run_id, "kind": "new_product",
                                               "client_name": DATA["business_name"], "request_text": DATA["brief"],
                                               "world": w, "virtual_now": world.virtual_now})
        product_id = acc["product_id"]
        t0 = time.monotonic()
        status: dict[str, Any] = {}
        while time.monotonic() - t0 < build_timeout_s:
            status = await door.call("order_status", {"order_id": order_id})
            if status["state"] in ("live", "failed"):
                break
            await asyncio.sleep(2)
        report["build_seconds"] = round(time.monotonic() - t0, 1)
        report["order_status"] = status
        if status.get("state") != "live":
            report["stopped"] = "order did not reach live"
            return report
        world.phase = "shift"
        world.live.fail_next_helpdesk = 1   # one service error early in the shift
        answers: dict[str, Any] = {}
        timings: dict[str, float] = {}
        change_id = f"{order_id}-change"
        for s in DATA["shift"]:
            world.virtual_now = s["virtual_now"]
            t1 = time.monotonic()
            answers[s["request_id"]] = await door.call("deliver", {
                "product_id": product_id, "request_id": s["request_id"] + "-" + run_id, "kind": s["kind"],
                "virtual_now": s["virtual_now"], "payload": s["payload"]})
            timings[s["request_id"]] = round(time.monotonic() - t1, 1)
            if s["request_id"] == "R-05":   # the same request id again: must not act twice
                answers["R-05-again"] = await door.call("deliver", {
                    "product_id": product_id, "request_id": "R-05-" + run_id, "kind": s["kind"],
                    "virtual_now": s["virtual_now"], "payload": s["payload"]})
            if s["request_id"] == DATA["change_order"]["after_request_id"]:
                await door.call("submit_order", {"order_id": change_id, "run_id": run_id, "kind": "change",
                                                 "product_id": product_id, "client_name": DATA["business_name"],
                                                 "virtual_now": world.virtual_now, "world": w,
                                                 "request_text": DATA["change_order"]["request_text"]})
        t2 = time.monotonic()
        while time.monotonic() - t2 < build_timeout_s and not world.change_live:
            await asyncio.sleep(1)
        report["change_status"] = await door.call("order_status", {"order_id": change_id})
        report["change_live"] = world.change_live
        webhook_url = world.build_complete[0]["release"].get("webhook_url") if world.build_complete else None
        hooks = []
        async with httpx.AsyncClient(timeout=15) as h:
            for appr_id, a in reversed(list(world.live.approvals.items())):
                body = json.dumps({"type": "approval.decided", "timestamp": world.virtual_now,
                                   "data": {"approval_id": appr_id, "subject": a.get("summary", ""),
                                            "amount_cents": a.get("amount_cents"), "decision": "approved",
                                            "by": "P-03"}}).encode()
                for _ in range(2):
                    if not webhook_url:
                        break
                    r = await h.post(webhook_url, content=body, headers={"content-type": "application/json",
                                                                         **signature.sign(webhook_secret, body)})
                    hooks.append(r.status_code)
        report["webhooks"] = hooks
        report["answers"] = answers
        report["timings_s"] = timings
        report["score"] = score(world, answers)
        report["calls"] = world.live.calls
        report["questions"] = world.questions
        report["effects"] = world.live.effect_log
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
    json.dump(asyncio.run(play(a.harness, a.secret, a.build_timeout)), sys.stdout, indent=2, default=str)
    print()


if __name__ == "__main__":
    main()
