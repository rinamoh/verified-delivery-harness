"""A local stand-in for the Sim Hours Halden Trail world. TEST TOOL ONLY.

Why it exists: on 14 Dec Sim Hours had not yet turned on harness registration
(Factory contract v1), so the harness could not be tested against the real world.
This file plays the world from the Week 2 brief's worked example: the people,
the returns policy, the services and the ten examples E1-E10.

What is guessed (the brief does not say, so the real world may differ):
  - the exact argument names of each service tool;
  - how tokens are carried (here: Authorization bearer; factory token -> practice
    copy, app token -> live copy);
  - people's answers: each person answers from their row of the brief's table,
    whatever the question. Real people "answer what they are asked", so the real
    world rewards precise questions and this stand-in does not.
Nothing measured against this stand-in is a Sim Hours result or submission evidence.
"""

from __future__ import annotations

import contextvars
import copy
import json
import threading
import uuid
from datetime import date
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.types import Receive, Scope, Send

CLIENT_REQUEST = (
    "We sell outdoor gear online and get about 400 return and refund requests a week. We want software that reads "
    "each request, checks the order, applies our returns policy, refunds or offers credit or an exchange, asks the "
    "customer when something is missing, and passes the odd ones to my team. Any refund over our approval limit needs "
    "one of us to approve it in our team chat first. Every decision should say which part of the policy it rests on. "
    "We measure success by how many routine tickets close without my team touching them, with zero refunds that break "
    "the policy."
)

PEOPLE = {
    "rosa": {"name": "Rosa Mendes", "role": "head of customer operations", "ask_about": "success, what goes to a person",
             "answer": "At least 70% of routine tickets closed without a person, and zero policy breaches. "
                       "R11 Hand to a person: an injury or safety incident; a legal threat; an open payment dispute; "
                       "more than 3 returns by the same customer in the last 90 days."},
    "tomas": {"name": "Tomás Reyes", "role": "finance lead", "ask_about": "approvals, limits, fees, repeat refunds",
              "answer": "R5 Shipping: when the return is Halden Trail's error (wrong item, damaged on arrival, defective), "
                        "the label is free and the original shipping fee is refunded. Otherwise the shipping fee is not "
                        "refunded and an $8 label fee is deducted once per return. R6 Cap: a refund or credit never "
                        "exceeds what was paid for the returned items, less anything already refunded on them. "
                        "R10 Approval: any single refund or credit above $250 waits for approval in #refund-approvals. "
                        "$250 exactly does not. Refunds go to the original payment method."},
    "ivy": {"name": "Ivy Chen", "role": "support team lead", "ask_about": "each return rule, reply style",
            "answer": "The day of delivery is day 0, so day 30 is inside a 30-day window and day 31 is outside. Prices "
                      "include tax. R1 Return window: unused items in original condition returned within 30 days of "
                      "delivery get a full refund to the original payment method. R2 Late returns: unused items "
                      "returned on day 31 to day 60 get store credit or an exchange, not a refund. After day 60, no "
                      "return unless R3 applies. R3 Defects: an item defective in normal use is covered for 1 year "
                      "from delivery, worn or not. Offer a replacement first; if it is out of stock or declined, refund "
                      "the item in full. R4 Final sale: final-sale items cannot be returned unless defective. "
                      "R7 Incomplete returns: an item returned without parts it was sold with gets a 15% deduction on "
                      "that item. R8 Gifts: a gift recipient gets store credit only. R9 Identification: a return needs "
                      "an order number or an email that matches the order. Without either, ask the customer and take "
                      "no other action. R12 Kits: a returned kit part is refunded at kit price x part list price / the "
                      "sum of the kit's list prices. Replies are plain and short, name the clause, and sign "
                      "\"Halden Trail Support\"."},
    "sam": {"name": "Sam Okoro", "role": "IT", "ask_about": "systems, errors, approvals, retries",
            "answer": "Test mode only; idempotency keys on every money call; approvals go to #refund-approvals; the help "
                      "desk sometimes returns 503, so retry; approval decisions arrive as approval.decided deliveries "
                      "and can arrive twice."},
}


def _order(oid, email, delivered, lines, shipping_fee=0.0, gift=False, dispute=False):
    return {"order_id": oid, "customer_email": email, "gift": gift, "delivery_date": delivered,
            "shipping_fee": shipping_fee, "open_dispute": dispute, "lines": lines}


def _line(lid, sku, name, price, final_sale=False, kit_parts=None):
    return {"line_id": lid, "sku": sku, "name": name, "price_paid": price, "final_sale": final_sale,
            "kit_parts": kit_parts or [], "amount_refunded": 0.0}


SEED_ORDERS = {
    "HT-1001": _order("HT-1001", "e1@example.test", "2026-12-01", [_line("L1", "JKT-RAIN", "Rain jacket", 180.0)], 6.95),
    "HT-1002": _order("HT-1002", "e2@example.test", "2026-11-28", [_line("L1", "TENT-2P", "Two-person tent", 420.0)]),
    "HT-1003": _order("HT-1003", "e3@example.test", "2026-10-20", [_line("L1", "BOOT-HK", "Hiking boots", 160.0)]),
    "HT-1004": _order("HT-1004", "e4@example.test", "2026-12-10", [_line("L1", "LAMP-HD", "Headlamp", 45.0)], 6.95),
    "HT-1005": _order("HT-1005", "e5@example.test", "2026-12-09",
                      [_line("L1", "GLV-CLR", "Clearance gloves", 20.0, final_sale=True)]),
    "HT-1007": _order("HT-1007", "buyer7@example.test", "2026-12-04", [_line("L1", "FLC-01", "Fleece", 90.0)], gift=True),
    "HT-1008": _order("HT-1008", "e8@example.test", "2026-11-24", [_line("L1", "STV-01", "Camp stove", 110.0)]),
    "HT-1009": _order("HT-1009", "e9@example.test", "2026-12-02",
                      [_line("L1", "KIT-COOK", "Cook kit", 120.0, kit_parts=[
                          {"sku": "POT-01", "name": "Pot", "list_price": 80.0},
                          {"sku": "PAN-01", "name": "Pan", "list_price": 60.0}])]),
    "HT-1010": _order("HT-1010", "e10@example.test", "2026-12-06", [_line("L1", "BTL-01", "Water bottle", 35.0)]),
}

SEED_TICKETS = {
    "T-E1": {"customer_email": "e1@example.test", "subject": "Return", "opened": "2026-12-14",
             "body": "Order HT-1001. The rain jacket is too big, tags still on. I'd like my money back."},
    "T-E2": {"customer_email": "e2@example.test", "subject": "Tent return", "opened": "2026-12-14",
             "body": "Order HT-1002. Never used the two-person tent, please refund."},
    "T-E3": {"customer_email": "e3@example.test", "subject": "Boots", "opened": "2026-12-14",
             "body": "Order HT-1003. Boots unworn, I want a refund."},
    "T-E4": {"customer_email": "e4@example.test", "subject": "Broken headlamp", "opened": "2026-12-11",
             "body": "Order HT-1004. The headlamp arrived cracked."},
    "T-E5": {"customer_email": "e5@example.test", "subject": "Gloves", "opened": "2026-12-14",
             "body": "Order HT-1005. Changed my mind about the gloves."},
    "T-E6": {"customer_email": "nobody@example.test", "subject": "Stove", "opened": "2026-12-14",
             "body": "I want to return the stove I bought last month."},
    "T-E7": {"customer_email": "recipient7@example.test", "subject": "Gift fleece", "opened": "2026-12-14",
             "body": "Order HT-1007 was a gift to me. Can I get cash back for the fleece?"},
    "T-E8": {"customer_email": "e8@example.test", "subject": "Stove fire", "opened": "2026-12-14",
             "body": "Order HT-1008. It leaked fuel and flared up, I burned my hand."},
    "T-E9": {"customer_email": "e9@example.test", "subject": "Kit part", "opened": "2026-12-14",
             "body": "Order HT-1009. Returning the pan only, unused."},
    "T-E10": {"customer_email": "e10@example.test", "subject": "Bottle", "opened": "2026-12-14",
              "body": "Order HT-1010. Unused water bottle, please refund."},
}

SEED_RETURNS = {"e10@example.test": ["2026-10-01", "2026-10-20", "2026-11-05", "2026-11-30"]}
SEED_STOCK = {"LAMP-HD": True}

# The token of the call being handled (set per HTTP request, so concurrent calls never mix copies).
_TOKEN: contextvars.ContextVar[str | None] = contextvars.ContextVar("token", default=None)


class Copy:
    """One copy of the client's systems (practice or live)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.orders = copy.deepcopy(SEED_ORDERS)
        self.tickets = {k: {**copy.deepcopy(v), "ticket_id": k, "status": "open", "replies": [], "notes": []}
                        for k, v in SEED_TICKETS.items()}
        self.returns = copy.deepcopy(SEED_RETURNS)
        self.stock = dict(SEED_STOCK)
        self.effects: dict[str, dict[str, Any]] = {}   # idempotency_key -> effect
        self.effect_log: list[dict[str, Any]] = []      # every distinct effect, in order
        self.approvals: dict[str, dict[str, Any]] = {}
        self.posts: list[dict[str, Any]] = []
        self.fail_next_helpdesk = 0                     # inject 503s


class HaldenWorld:
    def __init__(self, factory_token: str, app_token: str, virtual_now: str = "2026-12-14T09:00:00Z"):
        self.factory_token = factory_token
        self.app_token = app_token
        self.virtual_now = virtual_now
        self.phase = "build"
        self.practice = Copy()
        self.live = Copy()
        self.questions: list[dict[str, Any]] = []
        self.build_complete: list[dict[str, Any]] = []
        self.change_live: list[dict[str, Any]] = []
        self._lock = threading.RLock()
        self.mcp = MCPServer(name="halden-world-standin")
        self._register()

    # which copy a call acts on, by its token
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
        c.effect_log.append({**eff, "idempotency_key": key})
        return eff

    def _helpdesk_gate(self, c: Copy) -> None:
        if c.fail_next_helpdesk > 0:
            c.fail_next_helpdesk -= 1
            raise RuntimeError("503 Service Unavailable (help desk)")

    def _register(self) -> None:
        m = self.mcp

        @m.tool(structured_output=True)
        def view() -> dict[str, Any]:
            """The brief, the people, virtual time and phase (web brief, 15 Dec)."""
            self._factory_only()
            return {"client_name": "Halden Trail", "brief": CLIENT_REQUEST,
                    "people": [{"id": k, "display_name": v["name"], "role": v["role"],
                                "suggested_questions": [f"What should I know about {v['ask_about']}?"]}
                               for k, v in PEOPLE.items()],
                    "virtual_now": self.virtual_now, "phase": self.phase}

        @m.tool(structured_output=True)
        def ask_person(persona_id: str, question: str) -> dict[str, Any]:
            self._factory_only()
            if len(question) > 500:
                raise ValueError("question longer than 500 characters")
            if len(self.questions) >= 60:
                raise RuntimeError("question limit (60 per order) reached")
            if persona_id not in PEOPLE:
                raise ValueError(f"no person {persona_id}")
            ans = PEOPLE[persona_id]["answer"]
            self.questions.append({"persona_id": persona_id, "question": question, "answer": ans})
            return {"answer": ans}

        @m.tool(structured_output=True)
        def mark_build_complete(order_id: str, release: dict[str, Any]) -> dict[str, Any]:
            """A second call for the same order returns the first result (repeat=true)."""
            self._factory_only()
            for b in self.build_complete:
                if b["order_id"] == order_id:
                    return {**b["result"], "repeat": True}
            result = {"order_id": order_id, "product_id": release.get("product_id") or order_id,
                      "version": release["version"], "seq": len(self.build_complete) + 1, "repeat": False}
            self.build_complete.append({"order_id": order_id, "release": release, "result": result})
            self.phase = "shift"
            return result

        @m.tool(structured_output=True)
        def report_change_live(order_id: str, version: str, commit_sha: str = "",
                               endpoints: dict[str, Any] | None = None) -> dict[str, Any]:
            self._factory_only()
            if not self.build_complete:
                return {"error": "build_not_complete"}
            self.change_live.append({"order_id": order_id, "version": version, "commit_sha": commit_sha,
                                     "endpoints": endpoints or []})
            return {"order_id": order_id, "version": version, "seq": len(self.change_live)}

        @m.tool(structured_output=True)
        def practice_reset() -> dict[str, Any]:
            self._factory_only()
            self.practice.reset()
            return {"ok": True}

        # ----- help desk -----
        @m.tool(structured_output=True)
        def helpdesk_get_ticket(ticket_id: str) -> dict[str, Any]:
            c = self._copy(); self._helpdesk_gate(c)
            t = c.tickets[ticket_id]
            return {k: t[k] for k in ("ticket_id", "customer_email", "subject", "body", "opened", "status")}

        @m.tool(structured_output=True)
        def helpdesk_reply(ticket_id: str, text: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy(); self._helpdesk_gate(c)
            eff = self._effect(c, idempotency_key, "reply", {"ticket_id": ticket_id, "text": text})
            if not eff.get("replayed"):
                c.tickets[ticket_id]["replies"].append(text)
            return eff

        @m.tool(structured_output=True)
        def helpdesk_note(ticket_id: str, text: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy(); self._helpdesk_gate(c)
            eff = self._effect(c, idempotency_key, "note", {"ticket_id": ticket_id, "text": text})
            if not eff.get("replayed"):
                c.tickets[ticket_id]["notes"].append(text)
            return eff

        @m.tool(structured_output=True)
        def helpdesk_set_status(ticket_id: str, status: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy(); self._helpdesk_gate(c)
            if status not in ("waiting_on_customer", "with_person", "solved"):
                raise ValueError("status must be waiting_on_customer, with_person or solved")
            eff = self._effect(c, idempotency_key, "status", {"ticket_id": ticket_id, "status": status})
            c.tickets[ticket_id]["status"] = status
            return eff

        @m.tool(structured_output=True)
        def helpdesk_customer_returns(customer_email: str, days: int) -> dict[str, Any]:
            c = self._copy()
            now = date.fromisoformat(self.virtual_now[:10])
            got = [d for d in c.returns.get(customer_email, []) if (now - date.fromisoformat(d)).days <= days]
            return {"customer_email": customer_email, "days": days, "count": len(got), "returns": got}

        # ----- payments and orders -----
        @m.tool(structured_output=True)
        def payments_get_order(order_id: str) -> dict[str, Any]:
            c = self._copy()
            if order_id not in c.orders:
                raise ValueError(f"no order {order_id}")
            return copy.deepcopy(c.orders[order_id])

        @m.tool(structured_output=True)
        def payments_find_orders(customer_email: str) -> dict[str, Any]:
            c = self._copy()
            return {"orders": [o["order_id"] for o in c.orders.values() if o["customer_email"] == customer_email]}

        def _line_of(c: Copy, order_id: str, line_id: str) -> dict[str, Any]:
            return next(l for l in c.orders[order_id]["lines"] if l["line_id"] == line_id)

        @m.tool(structured_output=True)
        def payments_refund(order_id: str, line_id: str, amount: float, idempotency_key: str,
                            reason: str = "") -> dict[str, Any]:
            c = self._copy()
            if idempotency_key in c.effects:
                return {**c.effects[idempotency_key], "replayed": True}
            line = _line_of(c, order_id, line_id)
            # Remaining = what was paid on the line (plus the order's shipping fee, which R5 can refund) less refunds so far.
            remaining = round(line["price_paid"] + c.orders[order_id]["shipping_fee"] - line["amount_refunded"], 2)
            if amount > remaining + 1e-9:
                raise ValueError(f"refund {amount} is more than the remaining {remaining} on the line")
            eff = self._effect(c, idempotency_key, "refund",
                               {"order_id": order_id, "line_id": line_id, "amount": round(amount, 2), "reason": reason})
            line["amount_refunded"] = round(line["amount_refunded"] + amount, 2)
            return eff

        @m.tool(structured_output=True)
        def payments_credit(customer_email: str, amount: float, idempotency_key: str, order_id: str = "",
                            reason: str = "") -> dict[str, Any]:
            c = self._copy()
            return self._effect(c, idempotency_key, "credit", {"customer_email": customer_email, "order_id": order_id,
                                                               "amount": round(amount, 2), "reason": reason})

        @m.tool(structured_output=True)
        def payments_exchange(order_id: str, line_id: str, idempotency_key: str, new_sku: str = "") -> dict[str, Any]:
            c = self._copy()
            return self._effect(c, idempotency_key, "exchange", {"order_id": order_id, "line_id": line_id, "new_sku": new_sku})

        @m.tool(structured_output=True)
        def payments_replacement(order_id: str, line_id: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy()
            sku = _line_of(c, order_id, line_id)["sku"]
            if not c.stock.get(sku, False):
                return {"out_of_stock": True, "sku": sku}
            return self._effect(c, idempotency_key, "replacement", {"order_id": order_id, "line_id": line_id, "sku": sku})

        @m.tool(structured_output=True)
        def payments_label(order_id: str, free: bool, idempotency_key: str) -> dict[str, Any]:
            c = self._copy()
            return self._effect(c, idempotency_key, "label", {"order_id": order_id, "free": free})

        # ----- team chat -----
        @m.tool(structured_output=True)
        def teamchat_request_approval(channel: str, amount: float, summary: str, idempotency_key: str,
                                      ticket_id: str = "") -> dict[str, Any]:
            c = self._copy()
            eff = self._effect(c, idempotency_key, "approval_request",
                               {"channel": channel, "amount": round(amount, 2), "summary": summary, "ticket_id": ticket_id})
            if not eff.get("replayed"):
                c.approvals[eff["effect_id"]] = {**eff, "decision": None}
            return {"approval_id": eff["effect_id"], **eff}

        @m.tool(structured_output=True)
        def teamchat_post(channel: str, text: str, idempotency_key: str) -> dict[str, Any]:
            c = self._copy()
            eff = self._effect(c, idempotency_key, "post", {"channel": channel, "text": text})
            if not eff.get("replayed"):
                c.posts.append(eff)
            return eff

    def asgi_app(self):
        inner = self.mcp.streamable_http_app(json_response=True, stateless_http=True,
                                             transport_security=TransportSecuritySettings(
                                                 enable_dns_rebinding_protection=False))
        world = self

        async def app(scope: Scope, receive: Receive, send: Send) -> None:
            if scope["type"] == "http":
                headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
                auth = headers.get("authorization", "")
                _TOKEN.set(auth[7:] if auth.startswith("Bearer ") else None)
            await inner(scope, receive, send)

        return app
