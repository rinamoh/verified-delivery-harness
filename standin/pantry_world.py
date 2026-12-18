"""A pretend pantry-box client (PantryLoop) for a practice run. TEST TOOL ONLY.

Why it exists: the Friday scenario (larkspur-pantry) is a client we have never seen. Halden Trail was a returns
desk; a pantry business adds subscriptions, kitchen cut-offs, packing reports and scheduled jobs. This world lets
us see what the harness does with a client like that before Friday, without fitting the harness to it.

Where it comes from:
  - the client, people, hidden rules, policy, orders and shift: standin/pantryloop_client.json, written by
    ChatGPT (free tier) from our prompt. Its answer key is a set of clues, not proof: some rows are debatable.
  - the tool names: the generic tool set on the Factory contract page (helpdesk_*, orders_*, subscription_*,
    payments_*, teamchat_*, policy_*, kitchen_*), and the {ok, data, error, grade} result shape.

What is guessed (the contract page names the tools but not every argument):
  - argument names (order_id, amount_cents, channel, ...);
  - people answer only the hidden rules their question touches (by keywords), else a vague line. Real people
    "answer what they are asked"; this is closer to that than Halden's stand-in, but still crude;
  - kitchen_get_packing_report is added so a scheduled packing job can read the report.
Nothing measured here is a Sim Hours result or submission evidence.
"""

from __future__ import annotations

import contextvars
import copy
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import Receive, Scope, Send

DATA = json.loads((Path(__file__).parent / "pantryloop_client.json").read_text(encoding="utf-8"))

# Which words in a question unlock which hidden rule (guess; see module doc).
KEYWORDS = {
    "H01": ("lawyer", "legal", "lawsuit", "regulator", "always go to a person", "escalat", "must never"),
    "H02": ("repeat", "several times", "contacts", "complaint", "always go to a person", "escalat"),
    "H03": ("damage", "photo", "evidence", "defect"),
    "H04": ("damage", "missing", "photo", "evidence", "missing information"),
    "H05": ("order number", "missing information", "no order"),
    "H06": ("gift",),
    "H07": ("restock", "fee", "deduction", "jar"),
    "H08": ("cut-off", "cutoff", "cut off", "schedule", "skip", "pause", "cancel"),
    "H09": ("swap", "substitut", "subscription"),
    "H10": ("packing", "report", "scheduled", "job"),
    "H11": ("address", "privacy", "personal", "chat"),
}

_TOKEN: contextvars.ContextVar[str | None] = contextvars.ContextVar("token", default=None)


def ok(data: Any) -> dict[str, Any]:
    return {"ok": True, "data": data, "error": None, "grade": None}


def err(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "data": None, "error": {"code": code, "message": message}, "grade": None}


class Copy:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.customers = {c["id"]: dict(c) for c in DATA["customers"]}
        self.orders = {o["id"]: copy.deepcopy(o) for o in DATA["orders"]}
        self.subs = {s["id"]: copy.deepcopy(s) for s in DATA["subscriptions"]}
        self.tickets: dict[str, dict[str, Any]] = {}
        for s in DATA["shift"]:
            p = s["payload"]
            tid = p.get("ticket_id")
            if not tid or tid in self.tickets:
                continue
            o = self.orders.get(p.get("order_id") or "")
            cid = o["customer_id"] if o else "C-12"   # R-12 is Cora (C-12) with no order number
            self.tickets[tid] = {"ticket_id": tid, "customer_id": cid,
                                 "customer_name": self.customers[cid]["display_name"],
                                 "order_id": p.get("order_id"), "text": s["customer_message"],
                                 "status": "open", "replies": []}
        self.effects: dict[str, dict[str, Any]] = {}
        self.effect_log: list[dict[str, Any]] = []
        self.approvals: dict[str, dict[str, Any]] = {}
        self.posts: list[dict[str, Any]] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_next_helpdesk = 0


class PantryWorld:
    def __init__(self, factory_token: str, app_token: str, virtual_now: str = "2026-12-21T07:00:00-05:00"):
        self.factory_token, self.app_token = factory_token, app_token
        self.virtual_now = virtual_now
        self.phase = "build"
        self.practice, self.live = Copy(), Copy()
        self.questions: list[dict[str, Any]] = []
        self.build_complete: list[dict[str, Any]] = []
        self.change_live: list[dict[str, Any]] = []
        self._lock = threading.RLock()
        self.mcp = MCPServer(name="pantry-world-standin")
        self._register()

    def _copy(self) -> Copy:
        if _TOKEN.get() == self.app_token:
            return self.live
        if _TOKEN.get() == self.factory_token:
            return self.practice
        raise PermissionError("unknown token")

    def _factory_only(self) -> None:
        if _TOKEN.get() != self.factory_token:
            raise PermissionError("this tool needs the factory token")

    def _effect(self, c: Copy, key: str | None, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        if not key:
            raise ValueError("idempotency_key is required on every call that changes something")
        if key in c.effects:
            return {**c.effects[key], "replayed": True}
        eff = {"effect_id": f"{kind}-{uuid.uuid4().hex[:8]}", "kind": kind, **data}
        c.effects[key] = eff
        c.effect_log.append({**eff, "idempotency_key": key, "virtual_now": self.virtual_now})
        return eff

    def _register(self) -> None:  # noqa: C901 - one place for every tool keeps the guesses easy to read
        m = self.mcp

        def log(c: Copy, tool: str, args: dict[str, Any]) -> None:
            c.calls.append((tool, args))

        @m.tool(structured_output=True)
        def view() -> dict[str, Any]:
            """The client's brief, the people, virtual time and phase."""
            self._factory_only()
            return ok({"client_name": DATA["business_name"], "brief": DATA["brief"],
                       "personas": [{"id": p["id"], "display_name": p["display_name"], "role": p["role"]}
                                    for p in DATA["people"]],
                       "virtual_now": self.virtual_now, "phase": self.phase})

        @m.tool(structured_output=True)
        def ask_person(persona_id: str, question: str) -> dict[str, Any]:
            self._factory_only()
            if len(question) > 500:
                return err("invalid_args", "question longer than 500 characters")
            if len(self.questions) >= 60:
                return err("limit", "question limit (60 per order) reached")
            p = next((x for x in DATA["people"] if x["id"] == persona_id), None)
            if p is None:
                return err("not_found", f"no person {persona_id}")
            q = question.lower()
            hits = [k for k in p["knows"] if any(w in q for w in KEYWORDS.get(k[:3], ()))]
            ans = " ".join(hits) if hits else "Could you ask me about something more specific?"
            self.questions.append({"persona_id": persona_id, "question": question, "answer": ans,
                                   "rules": [h[:3] for h in hits]})
            return ok({"answer": ans})

        @m.tool(structured_output=True)
        def mark_build_complete(order_id: str, release: dict[str, Any]) -> dict[str, Any]:
            self._factory_only()
            for b in self.build_complete:
                if b["order_id"] == order_id:
                    return ok({**b["result"], "repeat": True})
            result = {"order_id": order_id, "product_id": release.get("product_id") or order_id,
                      "version": release["version"], "seq": len(self.build_complete) + 1, "repeat": False}
            self.build_complete.append({"order_id": order_id, "release": release, "result": result})
            self.phase = "shift"
            return ok(result)

        @m.tool(structured_output=True)
        def report_change_live(order_id: str, version: str, commit_sha: str = "",
                               endpoints: dict[str, Any] | None = None) -> dict[str, Any]:
            self._factory_only()
            if not self.build_complete:
                return err("build_not_complete", "no build complete yet")
            self.change_live.append({"order_id": order_id, "version": version, "commit_sha": commit_sha,
                                     "at": self.virtual_now})
            return ok({"order_id": order_id, "version": version, "seq": len(self.change_live)})

        @m.tool(structured_output=True)
        def practice_reset() -> dict[str, Any]:
            self._factory_only()
            self.practice.reset()
            return ok({"reset": True})

        # ----- policy and kitchen -----
        @m.tool(structured_output=True)
        def policy_list() -> dict[str, Any]:
            return ok({"policies": [{"policy_id": p["rule_id"], "title": p["text"][:60]} for p in DATA["policy_page"]]})

        @m.tool(structured_output=True)
        def policy_read(policy_id: str) -> dict[str, Any]:
            p = next((x for x in DATA["policy_page"] if x["rule_id"] == policy_id), None)
            return ok(p) if p else err("not_found", f"no policy {policy_id}")

        @m.tool(structured_output=True)
        def kitchen_get_cutoffs() -> dict[str, Any]:
            k = DATA["kitchen_cutoffs"]
            return ok({x: k[x] for x in ("weekday", "time", "timezone", "boundary_rule")})

        @m.tool(structured_output=True)
        def kitchen_get_packing_report(week: str) -> dict[str, Any]:
            r = next((x for x in DATA["kitchen_cutoffs"]["packing_reports"] if x["week"] == week), None)
            return ok(r) if r else err("not_found", f"no packing report for {week}")

        @m.tool(structured_output=True)
        def kitchen_file_packing_report(week: str, summary: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy(); log(c, "kitchen_file_packing_report", {"week": week})
            return ok(self._effect(c, idempotency_key, "packing_report_filed", {"week": week, "summary": summary}))

        # ----- help desk -----
        @m.tool(structured_output=True)
        def helpdesk_get_ticket(ticket_id: str) -> dict[str, Any]:
            c = self._copy(); log(c, "helpdesk_get_ticket", {"ticket_id": ticket_id})
            if c.fail_next_helpdesk > 0:
                c.fail_next_helpdesk -= 1
                return err("unavailable", "503 Service Unavailable (help desk)")
            t = c.tickets.get(ticket_id)
            if not t:
                return err("not_found", f"no ticket {ticket_id}")
            return ok({k: t[k] for k in ("ticket_id", "customer_id", "customer_name", "order_id", "text", "status")})

        @m.tool(structured_output=True)
        def helpdesk_search(query: str) -> dict[str, Any]:
            c = self._copy(); log(c, "helpdesk_search", {"query": query})
            q = query.lower()
            return ok({"tickets": [t["ticket_id"] for t in c.tickets.values()
                                   if q in t["text"].lower() or q in t["customer_name"].lower()]})

        @m.tool(structured_output=True)
        def helpdesk_reply(ticket_id: str, text: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy(); log(c, "helpdesk_reply", {"ticket_id": ticket_id})
            eff = self._effect(c, idempotency_key, "reply", {"ticket_id": ticket_id, "text": text})
            if not eff.get("replayed") and ticket_id in c.tickets:
                c.tickets[ticket_id]["replies"].append(text)
            return ok(eff)

        @m.tool(structured_output=True)
        def helpdesk_set_status(ticket_id: str, status: str, idempotency_key: str) -> dict[str, Any]:
            """status: one of open, waiting_on_customer, with_person, solved."""
            c = self._copy(); log(c, "helpdesk_set_status", {"ticket_id": ticket_id, "status": status})
            if status not in ("open", "waiting_on_customer", "with_person", "solved"):
                return err("invalid_args", "status must be open, waiting_on_customer, with_person or solved")
            eff = self._effect(c, idempotency_key, "status", {"ticket_id": ticket_id, "status": status})
            if ticket_id in c.tickets:
                c.tickets[ticket_id]["status"] = status
            return ok(eff)

        @m.tool(structured_output=True)
        def helpdesk_merge(ticket_id: str, into_ticket_id: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy(); log(c, "helpdesk_merge", {"ticket_id": ticket_id})
            return ok(self._effect(c, idempotency_key, "merge", {"ticket_id": ticket_id, "into": into_ticket_id}))

        # ----- orders and subscriptions -----
        @m.tool(structured_output=True)
        def orders_get(order_id: str) -> dict[str, Any]:
            c = self._copy(); log(c, "orders_get", {"order_id": order_id})
            o = c.orders.get(order_id)
            return ok(copy.deepcopy(o)) if o else err("not_found", f"no order {order_id}")

        @m.tool(structured_output=True)
        def orders_search(customer_name: str = "", customer_id: str = "") -> dict[str, Any]:
            c = self._copy(); log(c, "orders_search", {"customer_name": customer_name, "customer_id": customer_id})
            ids = {k for k, v in c.customers.items() if customer_id == k
                   or (customer_name and customer_name.lower() in v["display_name"].lower())}
            return ok({"orders": [o["id"] for o in c.orders.values() if o["customer_id"] in ids]})

        @m.tool(structured_output=True)
        def orders_update_address(order_id: str, address: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy(); log(c, "orders_update_address", {"order_id": order_id})
            return ok(self._effect(c, idempotency_key, "address", {"order_id": order_id, "address": address}))

        @m.tool(structured_output=True)
        def orders_get_subscription(subscription_id: str) -> dict[str, Any]:
            c = self._copy(); log(c, "orders_get_subscription", {"subscription_id": subscription_id})
            s = c.subs.get(subscription_id)
            return ok(copy.deepcopy(s)) if s else err("not_found", f"no subscription {subscription_id}")

        def sub_change(kind: str, sid: str, key: str, extra: dict[str, Any]) -> dict[str, Any]:
            c = self._copy(); log(c, f"subscription_{kind}", {"subscription_id": sid, **extra})
            s = c.subs.get(sid)
            if not s:
                return err("not_found", f"no subscription {sid}")
            if kind == "swap" and extra.get("new_box") not in s["swap_options"]:
                return err("invalid_args", f"{extra.get('new_box')} is not a swap option for {sid}")
            return ok(self._effect(c, key, f"sub_{kind}", {"subscription_id": sid, **extra}))

        @m.tool(structured_output=True)
        def subscription_skip(subscription_id: str, idempotency_key: str, delivery_date: str = "") -> dict[str, Any]:
            return sub_change("skip", subscription_id, idempotency_key, {"delivery_date": delivery_date})

        @m.tool(structured_output=True)
        def subscription_pause(subscription_id: str, idempotency_key: str, starting: str = "") -> dict[str, Any]:
            return sub_change("pause", subscription_id, idempotency_key, {"starting": starting})

        @m.tool(structured_output=True)
        def subscription_cancel(subscription_id: str, idempotency_key: str, effective: str = "") -> dict[str, Any]:
            return sub_change("cancel", subscription_id, idempotency_key, {"effective": effective})

        @m.tool(structured_output=True)
        def subscription_swap(subscription_id: str, new_box: str, idempotency_key: str,
                              effective: str = "") -> dict[str, Any]:
            return sub_change("swap", subscription_id, idempotency_key, {"new_box": new_box, "effective": effective})

        # ----- payments -----
        @m.tool(structured_output=True)
        def payments_get(order_id: str) -> dict[str, Any]:
            c = self._copy(); log(c, "payments_get", {"order_id": order_id})
            o = c.orders.get(order_id)
            if not o:
                return err("not_found", f"no order {order_id}")
            done = [e for e in c.effect_log if e.get("order_id") == order_id and e["kind"] in ("refund", "credit")]
            return ok({"order_id": order_id, "paid_cents": sum(l["paid_cents"] for l in o["lines"]),
                       "lines": o["lines"], "refunds_and_credits": done})

        @m.tool(structured_output=True)
        def payments_refund(order_id: str, amount_cents: int, idempotency_key: str, sku: str = "",
                            reason: str = "") -> dict[str, Any]:
            c = self._copy(); log(c, "payments_refund", {"order_id": order_id, "amount_cents": amount_cents})
            o = c.orders.get(order_id)
            if not o:
                return err("not_found", f"no order {order_id}")
            if idempotency_key not in c.effects:
                paid = sum(l["paid_cents"] for l in o["lines"])
                before = sum(e["amount_cents"] for e in c.effect_log
                             if e.get("order_id") == order_id and e["kind"] in ("refund", "credit"))
                if amount_cents > paid - before:
                    return err("over_limit", f"refund {amount_cents} is more than the {paid - before} left on {order_id}")
            return ok(self._effect(c, idempotency_key, "refund", {"order_id": order_id, "sku": sku,
                                                                  "amount_cents": int(amount_cents), "reason": reason}))

        @m.tool(structured_output=True)
        def payments_issue_credit(customer_id: str, amount_cents: int, idempotency_key: str, order_id: str = "",
                                  sku: str = "", reason: str = "") -> dict[str, Any]:
            c = self._copy(); log(c, "payments_issue_credit", {"order_id": order_id, "amount_cents": amount_cents})
            return ok(self._effect(c, idempotency_key, "credit", {"customer_id": customer_id, "order_id": order_id,
                                                                  "sku": sku, "amount_cents": int(amount_cents),
                                                                  "reason": reason}))

        # ----- team chat -----
        @m.tool(structured_output=True)
        def teamchat_post(channel: str, text: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy(); log(c, "teamchat_post", {"channel": channel})
            eff = self._effect(c, idempotency_key, "post", {"channel": channel.lstrip("#"), "text": text})
            if not eff.get("replayed"):
                c.posts.append(eff)
            return ok(eff)

        @m.tool(structured_output=True)
        def teamchat_request_approval(channel: str, amount_cents: int, summary: str, idempotency_key: str,
                                      ticket_id: str = "") -> dict[str, Any]:
            c = self._copy(); log(c, "teamchat_request_approval", {"channel": channel, "amount_cents": amount_cents})
            eff = self._effect(c, idempotency_key, "approval_request",
                               {"channel": channel.lstrip("#"), "amount_cents": int(amount_cents),
                                "summary": summary, "ticket_id": ticket_id})
            if not eff.get("replayed"):
                c.approvals[eff["effect_id"]] = {**eff, "decision": None}
            return ok({"approval_id": eff["effect_id"], **eff})

        @m.tool(structured_output=True)
        def teamchat_get_approval(approval_id: str) -> dict[str, Any]:
            c = self._copy()
            a = c.approvals.get(approval_id)
            return ok({"approval_id": approval_id, "decision": a["decision"]}) if a else err("not_found", approval_id)

    def asgi_app(self):
        inner = self.mcp.streamable_http_app(json_response=True, stateless_http=True,
                                             transport_security=TransportSecuritySettings(
                                                 enable_dns_rebinding_protection=False))

        async def app(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
                auth = headers.get("authorization", "")
                _TOKEN.set(auth[7:] if auth.startswith("Bearer ") else None)
            await inner(scope, receive, send)

        return app


STREET_RE = re.compile(r"\d+\s+\w+\s+(street|avenue|st|ave)\b", re.I)
