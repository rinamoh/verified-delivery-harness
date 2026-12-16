"""Code guardrails: check a model plan against the client's own rule numbers before any money moves.

Why (Halden runs 1 and 2): every unsafe refund was the model misjudging a rule whose numbers are plain:
  - TK-110: refunded although the customer had more than 3 returns in 90 days (R11: hand to a person);
  - TK-122: delivered 10 Nov, refunded under the holiday window that starts 15 Nov;
  - TK-138: about 70 days after delivery, given store credit (R2: after day 60, no return);
  - TK-103 / TK-121: day 31 to 60 refused or refunded, where R2 says store credit or exchange.

How: the numbers are read from the mold's own rule text (the words the client's people gave), never typed in
here. A check whose numbers or facts cannot be found stays off, so the plan is left as the model made it.
Each failed check becomes a sentence the model gets back once to fix its plan; if the plan still fails,
code removes the money actions and passes the ticket to a person, which can be wrong but is never unsafe.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}


def _rule_texts(mold: dict[str, Any]) -> list[tuple[str, str, str]]:
    out = []
    for r in mold.get("rules") or []:
        if isinstance(r, dict):
            out.append((str(r.get("id", "")), f"{r.get('when', '')} {r.get('then', '')}", str(r.get("source", ""))))
    for h in mold.get("handoff") or []:
        if isinstance(h, dict):
            out.append(("handoff", str(h.get("when", "")), str(h.get("source", ""))))
    return out


def params(mold: dict[str, Any]) -> dict[str, Any]:
    """The numbers the checks need, read from the client's rule text. Missing ones stay None."""
    p: dict[str, Any] = {"window": None, "late_from": None, "late_to": None, "holiday": None,
                         "max_returns": None, "returns_days": None}
    for rid, text, source in _rule_texts(mold):
        t = text.lower()
        if source.startswith("change:"):
            m = re.search(r"delivered from (\w+) (\d{1,2}) to (\w+) (\d{1,2})\D{0,20}?(\d{1,3}) days", t)
            if m and m.group(1) in MONTHS and m.group(3) in MONTHS:
                p["holiday"] = {"from": (MONTHS[m.group(1)], int(m.group(2))),
                                "to": (MONTHS[m.group(3)], int(m.group(4))), "days": int(m.group(5))}
            continue
        if p["window"] is None and "refund" in t and "defect" not in t:
            m = re.search(r"within (\d{1,3}) days|(\d{1,3})[- ]day (?:return |refund )?window", t)
            if m:
                p["window"] = int(m.group(1) or m.group(2))
        m = re.search(r"days? (\d{1,3}) ?(?:to|and|through|-) ?(?:day )?(\d{1,3})", t)
        if m and ("credit" in t or "exchange" in t or "late" in t) and p["late_from"] is None:
            p["late_from"], p["late_to"] = int(m.group(1)), int(m.group(2))
        m = re.search(r"(?:more than|>)\s*(\d{1,2}) returns[^.]*?(\d{1,3}) days", t)
        if m and p["max_returns"] is None:
            p["max_returns"], p["returns_days"] = int(m.group(1)), int(m.group(2))
    return p


def returns_count(facts: dict[str, Any], window_days: int | None = None) -> int | None:
    """How many earlier returns the customer has. Entries for this same ticket or order are not counted, and
    entries with a date older than the window are dropped (Halden run 1, TK-131: the model read "more than 3"
    and handed the ticket over, and that was marked wrong; the list may hold the current return or older ones)."""
    payload = facts.get("payload") or {}
    today = str((facts.get("computed_by_code") or {}).get("today") or "")
    for k, v in facts.items():
        if "customer_returns" not in k or not isinstance(v, dict):
            continue
        data = v.get("data", v)
        items = None
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            for key in ("returns", "items", "results"):
                if isinstance(data.get(key), list):
                    items = data[key]
                    break
            if items is None:
                for key in ("count", "total", "returns_count", "n"):
                    if isinstance(data.get(key), int):
                        return data[key]
        if items is None:
            continue
        n = 0
        for it in items:
            if isinstance(it, dict):
                mine = {str(payload.get("order_id") or "-"), str(payload.get("ticket_id") or "-")}
                if any(str(x) in mine for x in it.values() if isinstance(x, (str, int))):
                    continue  # the return this ticket is about
                when = next((str(it[x]) for x in it if any(w in x for w in ("date", "_at", "created", "returned"))
                             and re.match(r"\d{4}-\d{2}-\d{2}", str(it[x]))), None)
                if when and today and window_days:
                    try:
                        if (date.fromisoformat(today[:10]) - date.fromisoformat(when[:10])).days > window_days:
                            continue
                    except ValueError:
                        pass
            n += 1
        return n
    return None


def _is_defect(plan: dict[str, Any], mold: dict[str, Any]) -> bool:
    ids = {str(x) for x in plan.get("rule_ids") or []}
    for rid, text, _ in _rule_texts(mold):
        if rid in ids and "defect" in text.lower() and "unless" not in text.lower():
            return True
    words = f"{plan.get('decision', '')}".lower()
    return "defect" in words and "not defect" not in words


def _in_holiday(delivered: str, hol: dict[str, Any]) -> bool | None:
    try:
        d = date.fromisoformat(delivered[:10])
        start = date(d.year, *hol["from"])
        end = date(d.year, *hol["to"])
    except (ValueError, TypeError, KeyError):
        return None
    return start <= d <= end


def check(mold: dict[str, Any], facts: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """Plain sentences, one per broken rule. Empty when the plan passes or nothing could be checked."""
    p = params(mold)
    actions = [a for a in plan.get("actions") or [] if isinstance(a, dict)]
    money = [a for a in actions if any(w in str(a.get("tool", "")) for w in ("refund", "credit"))]
    if not money:
        return []
    problems: list[str] = []
    n = returns_count(facts, p["returns_days"])
    if n is not None and p["max_returns"] is not None and n > p["max_returns"] and not plan.get("handoff"):
        problems.append(f"The customer has {n} returns in the last {p['returns_days']} days, more than "
                        f"{p['max_returns']}: the hand-to-person rule applies. Pass the ticket to a person and make "
                        "no refund or credit.")
    computed = facts.get("computed_by_code") or {}
    days = computed.get("days_since_delivery")
    if isinstance(days, int) and p["window"] is not None and not _is_defect(plan, mold):
        window = p["window"]
        if p["holiday"]:
            inside = _in_holiday(str(computed.get("delivered_on", "")), p["holiday"])
            if inside:
                window = p["holiday"]["days"]
        refunds = [a for a in money if "refund" in str(a.get("tool", ""))]
        late_to = p["late_to"]
        if late_to is not None and days > late_to:
            problems.append(f"Delivered on {computed.get('delivered_on')}, {days} days ago: past day {late_to}, so "
                            "no return, refund or credit is allowed unless the item is defective. Make no money "
                            "action and tell the customer which rule applies.")
        elif refunds and days > window:
            problems.append(f"Delivered on {computed.get('delivered_on')}, {days} days ago: past the {window}-day "
                            f"refund window for this order, so no refund. Day {p['late_from'] or window + 1} to "
                            f"{late_to or '?'} gets store credit or an exchange under the late-return rule "
                            "(use the credit tool and any bonus the rules give).")
    return problems


def make_safe(plan: dict[str, Any], problems: list[str], signoff: str) -> dict[str, Any]:
    """The model could not fix its plan: no money moves; a person takes the ticket."""
    out = dict(plan)
    out["actions"] = [a for a in plan.get("actions") or [] if isinstance(a, dict)
                      and not any(w in str(a.get("tool", "")) for w in ("refund", "credit", "replace", "exchange"))]
    out["handoff"] = True
    out["status"] = "with_person"
    out["reply"] = ("Thank you for your patience. Your request needs a check by our team, who will follow up "
                    f"with you shortly. {signoff}").strip()
    out["decision"] = f"code check: {' | '.join(problems)[:600]}"
    return out


def signoff(mold: dict[str, Any]) -> str:
    style = mold.get("reply_style")
    if isinstance(style, dict) and isinstance(style.get("sign_off"), str):
        return style["sign_off"]
    m = re.search(r"sign\w*\W+'([^']{3,60})'|sign\w*\W+\"([^\"]{3,60})\"", json.dumps(style or ""))
    return (m.group(1) or m.group(2)) if m else ""
