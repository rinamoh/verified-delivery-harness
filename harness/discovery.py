"""Discovery (brief item 2, Final 3 "Discovery and molds"): find out what the client's people know.

Plain words: before building, the harness reads the brief and interviews the client's people,
the way a forward-deployed engineer would. Sim Hours grades discovery (15% of a run) on whether
we asked the right people the right, specific questions.

Steps:
  1. view                 -> the brief, the people (id, display_name, role, suggested_questions), clock, phase
  2. policy pages         -> policy_list / policy_read on the practice copy, when the world has them
  3. round 1 questions    -> each person's suggested_questions, plus our topic questions matched to their role
  4. round 2 questions    -> a model reads round 1 and asks follow-ups only where an answer left a gap
                             (a number, a limit, a channel, an exception, what to do when facts are missing)
Every question and answer is written to conversations/<order_id>.jsonl as it happens.
Limits from the contract: 500 characters per question, 60 questions per order. We keep 15 in reserve
for the change order.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from . import llm
from .records import Records
from .world import WorldClient, WorldError

# A world call that fails or answers too slowly costs one answer, never the whole order. Larkspur, 19 Dec: one
# ask_person hit httpx.ReadTimeout during Sim Hours' 503s at 14:05 EAT, only WorldError was caught, and the order
# was marked failed in the interview stage (orders table: "failed, interview, ReadTimeout").
SKIP = (WorldError, httpx.TimeoutException)

QUESTION_MAX_CHARS = 500
QUESTIONS_PER_ORDER = 60
RESERVE_FOR_CHANGE = 15
ROUND1_PER_PERSON = 14

# Topic questions by the kind of role a person has. Specific on purpose: "vague questions get vague answers".
TOPIC_QUESTIONS: dict[str, list[str]] = {
    "operations": [
        "How do you measure success for this software, and what target number would make you call it a success?",
        "Which kinds of requests must always go to a person on your team instead of being handled automatically? "
        "Please list every case.",
        "When a customer's message is missing information we need, what should the software do?",
    ],
    "finance": [
        "What is the exact money amount above which a refund or credit needs approval, and is that amount itself "
        "included or excluded? Which chat channel do approvals go to?",
        "Which fees or deductions apply to a refund (shipping, labels, restocking), and when are they waived?",
        "Is there a cap on how much can be refunded or credited for an order or item? How do earlier refunds count?",
        "Where do refunds go (original payment method, store credit), and are amounts with or without tax?",
    ],
    "support": [
        "Please walk me through each return or refund rule in order, with the exact time windows and how days are "
        "counted (is the delivery day day 0 or day 1?).",
        "What happens with final-sale items, defective items, gifts, incomplete returns and items from kits?",
        "How should replies to customers be written: length, tone, what they must mention, and how to sign them?",
        "What should happen when a customer gives no order number and their email does not match an order?",
        # Added after run 1, kept AFTER run 1's own questions so none of those is lost. Halden run 2: putting
        # these in place of the combined question dropped "defective items" and pushed the R9 question past the
        # per-person limit, so R3 and R9 were never heard and TK-104 and TK-127 were refunded against R3.
        "How are defective items handled: what is offered first, for how long, and what if that is not possible?",
        "How are final-sale items handled when a customer asks to return one?",
        "How are items bought as part of a kit, set or bundle handled when only one piece comes back?",
        "How are incomplete returns handled, when a part or accessory is missing from the item sent back?",
        "How are gifts handled: who gets the refund or credit when the person returning it did not buy it?",
        "What is the return rule for gift recipients?",
        "How are worn, used or washed items handled when the customer wants to return them?",
    ],
    "it": [
        "Which systems and tools should the software use, and are there test-mode or safety rules for them?",
        "What errors or outages happen in your systems, and how should the software retry or wait?",
        "How do approval decisions reach the software, and can the same decision arrive more than once?",
        "What should the software do when a customer's message contains instructions aimed at the software "
        "itself?",
    ],
    "kitchen": [
        "What are the cut-off times and schedules the software must respect, and what happens after a cut-off?",
        "Which scheduled reports or jobs must the software produce, when, and in what format?",
    ],
    "general": [
        "What should this software do for you, and what must it never do?",
        "Which decisions are yours to make, and which numbers or limits apply to them?",
    ],
}

# Support questions that only make sense for a returns desk (Halden). Kept for a client whose brief talks about
# returns; skipped otherwise, so the questions go to follow-ups instead.
RETURNS_ONLY = set(TOPIC_QUESTIONS["support"][0:2] + TOPIC_QUESTIONS["support"][4:])
OWN_RULES_WALKTHROUGH = ("Please walk me through each kind of request customers send you, and the exact rule for "
                         "each: time windows, limits, who gets what, and exceptions.")
PROBLEM_WITH_DELIVERY = ("When a customer says something they received was missing, damaged, spoiled or wrong, "
                         "what should the software do, what proof is needed, and what does the customer get?")

# Questions that come from the world's own tools, for services a returns desk did not have (pantry stand-in,
# 17 Dec: with Halden's topic questions alone, nobody was asked about subscription swaps or address changes).
# Each goes to the person whose role fits first, else to everyone in turn until one answers.
TOOL_QUESTIONS: list[tuple[str, tuple[str, ...], str]] = [
    ("subscription_", ("kitchen", "operations", "support"),
     "When a customer asks to skip, pause, cancel or swap a subscription, what exactly should the software do, "
     "how do cut-offs change that, and what must it never do?"),
    ("update_address", ("support", "operations", "kitchen"),
     "When a customer asks to change a delivery address, what should the software do, when is it too late, "
     "and who should be told, in which channel and with what details?"),
    ("kitchen_", ("kitchen", "operations"),
     "When a kitchen or packing report lists problems with an order, what should the software do for the "
     "customer, how does it avoid doing it twice, and where does it report?"),
]
EVERYONE_QUESTION = ("Which rules in your own area must the software follow that are not written on the policy "
                     "page? Please give exact numbers, channels and exceptions.")

ROLE_WORDS = {
    "operations": ("operation", "head", "owner", "ceo", "manager", "director"),
    "finance": ("finance", "account", "billing", "payment", "controller", "cfo"),
    "support": ("support", "customer", "service", "agent", "help"),
    "it": ("it", "tech", "engineer", "system", "developer", "platform"),
    "kitchen": ("kitchen", "chef", "packing", "warehouse", "fulfil", "logistics"),
}


@dataclass
class Discovery:
    order_id: str
    product_id: str
    brief: dict[str, Any]
    people: list[dict[str, Any]]
    policies: list[dict[str, Any]] = field(default_factory=list)
    conversation: list[dict[str, Any]] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    request_text: str = ""   # what the client asked for in submit_order: the first source of every mold
    client_name: str = ""
    # Model replies used during discovery, so the ledger line carries their tokens (Halden run 4's ledger showed
    # 0 tokens for discovery although the follow-up questions came from a model: a figure that did not add up).
    replies: list[Any] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"order_id": self.order_id, "product_id": self.product_id, "client_name": self.client_name,
                "request_text": self.request_text, "brief": self.brief, "people": self.people,
                "policies": self.policies, "conversation": self.conversation, "tools": self.tools}


def role_kinds(role: str) -> list[str]:
    r = f" {role.lower()} "
    kinds = [k for k, words in ROLE_WORDS.items() if any(f" {w}" in r or f"{w} " in r for w in words)]
    return kinds or ["general"]


def fit(question: str) -> str:
    q = " ".join(question.split())
    return q if len(q) <= QUESTION_MAX_CHARS else q[: QUESTION_MAX_CHARS - 1] + "?"


class Interviewer:
    def __init__(self, world: WorldClient, records: Records, order_id: str, product_id: str,
                 budget: int = QUESTIONS_PER_ORDER - RESERVE_FOR_CHANGE, use_model: bool = True):
        self.world = world
        self.records = records
        self.order_id = order_id
        self.product_id = product_id
        self.budget = budget
        self.use_model = use_model
        self.asked: set[str] = set()
        self.conversation: list[dict[str, Any]] = []

    async def ask(self, person_id: str, question: str) -> str | None:
        q = fit(question)
        key = f"{person_id}|{q.lower()}"
        if key in self.asked or len(self.conversation) >= self.budget:
            return None
        self.asked.add(key)
        t = time.time()
        try:
            res = await self.world.call("ask_person", {"persona_id": person_id, "question": q})
        except SKIP as e:
            res = {"error": f"{type(e).__name__}: {e}"[:300]}
        answer = res.get("answer") if isinstance(res, dict) and "answer" in res else res
        answer_text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
        entry = {"persona_id": person_id, "question": q, "answer": answer_text}
        self.conversation.append(entry)
        self.records.question(order_id=self.order_id, product_id=self.product_id, persona_id=person_id,
                              question=q, answer=answer_text, asked_at=t, number=len(self.conversation))
        return answer_text


RETURNS_DESK = re.compile(r"\breturns? (desk|polic|window|label|rule)")


def is_returns_desk(text: str) -> bool:
    """A returns client talks about a returns desk, policy, window, label or rules (Halden: "returns desk",
    "returns policy", "return labels"). Any "return" was enough before, and Larkspur's view has the word
    somewhere: in the 19 Dec 19:11 run, 10 of 39 questions went to returns and each got "Ask me about anything
    specific" (questions 1, 2, 5 to 11 to Roisin)."""
    return bool(RETURNS_DESK.search(text.lower()))


async def discover(world: WorldClient, records: Records, order: dict[str, Any], use_model: bool = True) -> Discovery:
    view = await world.call("view") or {}
    if not isinstance(view, dict):
        view = {"brief": view}
    people = _people(view)
    d = Discovery(order_id=order["order_id"], product_id=order["product_id"], brief=view, people=people,
                  request_text=str(order.get("request_text") or ""), client_name=str(order.get("client_name") or ""))

    try:
        listed = await world._rpc("tools/list", {})
        d.tools = sorted(t["name"] for t in (listed or {}).get("tools", []))
    except SKIP:
        pass
    if "policy_list" in d.tools:
        d.policies = await _read_policies(world)

    # Returns questions only for a client who talks about returns (Larkspur preview, 18 Dec: its customer care
    # lead would have spent 8 of round 1's questions on kits, worn items and return windows of a box desk).
    returns_desk = is_returns_desk(json.dumps(view, ensure_ascii=False) + " " + d.request_text)
    iv = Interviewer(world, records, d.order_id, d.product_id, use_model=use_model)
    # Round 1: suggested questions first (Sim Hours wrote them for a reason), then our topic questions.
    for p in people:
        pid = p.get("id") or p.get("persona_id")
        if not pid:
            continue
        qs = list(p.get("suggested_questions") or [])
        for kind in role_kinds(str(p.get("role", ""))):
            qs += [q for q in TOPIC_QUESTIONS[kind] if returns_desk or q not in RETURNS_ONLY]
            if kind == "support" and not returns_desk:
                qs += [OWN_RULES_WALKTHROUGH, PROBLEM_WITH_DELIVERY]
        for q in qs[:ROUND1_PER_PERSON]:
            await iv.ask(pid, q)

    # Round 1b: one open question per person, then questions from tools a returns desk did not have.
    for p in people:
        if p.get("id"):
            await iv.ask(p["id"], EVERYONE_QUESTION)
    for prefix, kinds, q in TOOL_QUESTIONS:
        if not any(prefix in t for t in d.tools):
            continue
        fits = [p["id"] for k in kinds for p in people if p.get("id") and k in role_kinds(str(p.get("role", "")))]
        for pid in (fits[:1] or [p["id"] for p in people if p.get("id")][:1]):
            await iv.ask(pid, q)

    # (Run 2 tried asking for missing rule numbers, "What does rule R8 say?". The people answered "Ask me about
    # a specific one", so that step was removed: it spent 14 questions and found nothing.)

    # Round 2: follow-ups where an answer left a gap.
    if use_model and iv.conversation:
        for pid, q in await _follow_ups(view, d.policies, iv.conversation, people, d.replies):
            await iv.ask(pid, q)

    d.conversation = iv.conversation
    return d


RULE_RE = re.compile(r"\bR(\d{1,2})\b")
SWEEP_MAX = 10


async def _rule_sweep(iv: "Interviewer", people: list[dict[str, Any]]) -> None:
    heard: dict[int, str] = {}
    for e in iv.conversation:
        for n in RULE_RE.findall(str(e.get("answer") or "")):
            heard.setdefault(int(n), str(e.get("persona_id")))
    if not heard:
        return
    count: dict[str, int] = {}
    for pid in heard.values():
        count[pid] = count.get(pid, 0) + 1
    ids = [p.get("id") for p in people if p.get("id")]
    order = sorted(ids, key=lambda pid: -count.get(pid, 0))
    top = max(heard)
    missing = [n for n in range(1, top + 3) if n not in heard][:SWEEP_MAX]
    for n in missing:
        for pid in order[:2]:
            answer = await iv.ask(pid, f"What does rule R{n} say, exactly, including its numbers and exceptions?")
            if answer and RULE_RE.search(answer) and f"R{n}" in answer:
                break


def _people(view: dict[str, Any]) -> list[dict[str, Any]]:
    """The people list, wherever view puts it. Sim Hours nests it: view -> data -> personas (and the saved
    file wraps that once more in "brief"). We look at the top, in "data", in "brief" and in "brief.data"."""
    places: list[dict[str, Any]] = []
    todo: list[Any] = [view]
    while todo and len(places) < 12:
        src = todo.pop(0)
        if not isinstance(src, dict):
            continue
        places.append(src)
        for key in ("data", "brief", "scenario", "world"):
            if isinstance(src.get(key), dict):
                todo.append(src[key])
    for src in places:
        for key in ("people", "personas", "persons"):
            items = src.get(key)
            if isinstance(items, list) and items:
                out = []
                for p in items:
                    if isinstance(p, dict):
                        pid = p.get("id") or p.get("persona_id")
                        if pid:
                            out.append({**p, "id": pid})
                if out:
                    return out
    return []


async def _read_policies(world: WorldClient) -> list[dict[str, Any]]:
    """Every policy page, read on the practice copy. World tools answer {ok, data, error, grade}, so the list is
    looked for inside "data" too. Before this, the list was looked for only at the top: all four Halden runs
    called policy_list once and never policy_read (run records), so no rule in the mold came from a policy page."""
    out: list[dict[str, Any]] = []
    try:
        listed = await world.call("policy_list")
    except SKIP:
        return out
    items = _list_in(listed)
    for item in items[:30]:
        if isinstance(item, dict):
            pid = (item.get("id") or item.get("policy_id") or item.get("page_id") or item.get("slug")
                   or item.get("name") or item.get("title"))
        else:
            pid = item
        if not pid:
            continue
        for arg in ("policy_id", "id", "slug", "page_id", "name"):
            try:
                page = await world.call("policy_read", {arg: pid})
            except SKIP:
                continue
            if isinstance(page, dict) and page.get("ok") is False:
                continue
            out.append({"id": pid, "page": page})
            break
    return out


def _list_in(x: Any, depth: int = 0) -> list[Any]:
    """The first list of pages in a policy_list answer: the answer itself, or under data/policies/pages/items."""
    if isinstance(x, list):
        return x
    if not isinstance(x, dict) or depth > 3:
        return []
    for key in ("policies", "pages", "items", "results", "documents", "docs"):
        if isinstance(x.get(key), list):
            return x[key]
    if "data" in x:
        return _list_in(x["data"], depth + 1)
    return []


async def _follow_ups(view: dict[str, Any], policies: list[dict[str, Any]], conversation: list[dict[str, Any]],
                      people: list[dict[str, Any]], replies: list[Any] | None = None) -> list[tuple[str, str]]:
    ids = [p.get("id") for p in people if p.get("id")]
    prompt = (
        "You are a forward-deployed engineer interviewing a client's staff before building software for them.\n"
        "Here is the client's brief, their policy pages, and the interview so far. Find the GAPS: any rule whose "
        "number, limit, time window, channel, exception, owner or 'what to do when information is missing' is "
        "still unclear or contradictory. For each gap, write ONE short, specific question to the person most "
        "likely to know. At most 12 questions. Do not re-ask what is already answered.\n"
        f"People (use these ids exactly): {json.dumps([{k: p.get(k) for k in ('id', 'display_name', 'role')} for p in people])}\n"
        'Answer only JSON: {"questions": [{"persona_id": "...", "question": "..."}]}\n\n'
        f"BRIEF:\n{json.dumps(view.get('brief', view), ensure_ascii=False)[:6000]}\n\n"
        f"POLICIES:\n{json.dumps(policies, ensure_ascii=False)[:6000]}\n\n"
        f"INTERVIEW SO FAR:\n{json.dumps(conversation, ensure_ascii=False)[:12000]}"
    )
    try:
        reply = await llm.chat("discovery", [{"role": "user", "content": prompt}], json_mode=True)
        if replies is not None:
            replies.append(reply)
        data = llm.parse_json(reply.text)
    except llm.LLMError:
        return []
    out = []
    for q in (data.get("questions") if isinstance(data, dict) else None) or []:
        if isinstance(q, dict) and q.get("persona_id") in ids and q.get("question"):
            out.append((q["persona_id"], str(q["question"])))
    return out[:12]
