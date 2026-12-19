"""Policy pages are found inside the {ok, data, ...} answer (all four Halden runs called policy_list and never
policy_read), and returns-desk questions are kept only for a client who talks about returns."""
from __future__ import annotations

import asyncio

from harness import discovery
from harness.world import WorldError


class FakeWorld:
    def __init__(self, listed):
        self.listed = listed
        self.read: list[dict] = []

    async def call(self, tool, args=None):
        if tool == "policy_list":
            return self.listed
        if tool == "policy_read":
            if "policy_id" not in (args or {}):
                raise WorldError("invalid args")
            self.read.append(args)
            return {"ok": True, "data": {"text": f"page {args['policy_id']}"}, "error": None, "grade": None}
        raise WorldError(tool)


def test_policy_pages_inside_the_envelope_are_read():
    w = FakeWorld({"ok": True, "data": {"policies": [{"policy_id": "P1"}, {"policy_id": "P2"}]},
                   "error": None, "grade": None})
    pages = asyncio.run(discovery._read_policies(w))
    assert [p["id"] for p in pages] == ["P1", "P2"] and len(w.read) == 2


def test_policy_list_shapes():
    assert discovery._list_in([1, 2]) == [1, 2]
    assert discovery._list_in({"policies": ["a"]}) == ["a"]
    assert discovery._list_in({"ok": True, "data": ["a", "b"]}) == ["a", "b"]
    assert discovery._list_in({"ok": True, "data": {"pages": [{"id": "x"}]}}) == [{"id": "x"}]
    assert discovery._list_in({"ok": False, "data": None}) == []


def test_returns_questions_only_for_a_returns_client():
    support = discovery.TOPIC_QUESTIONS["support"]
    kept = [q for q in support if q not in discovery.RETURNS_ONLY]
    assert len(kept) == 2 and any("replies" in q for q in kept) and any("order number" in q for q in kept)


def test_clock_by_code_gives_the_weekday():
    from harness.templates.app.app.engine import _clock
    c = _clock("2026-12-21T08:00:00-05:00")
    assert c == {"date": "2026-12-21", "weekday": "Monday", "time": "08:00", "utc_offset": "-5h"}
    assert _clock("2026-12-21T08:00:00Z")["utc_offset"] == "+0h" and _clock("not a time") is None


def test_mold_example_names_no_real_person():
    from harness import mold
    text = str(mold.SCHEMA_HINT)
    assert "rosa" not in text and "tomas" not in text


def test_a_slow_answer_costs_one_question_not_the_order(tmp_path):
    """Larkspur, 19 Dec: one ask_person hit httpx.ReadTimeout during Sim Hours' 503s and the order failed."""
    import httpx
    from harness.records import Records

    class SlowWorld:
        calls = 0

        async def call(self, tool, args=None):
            SlowWorld.calls += 1
            if SlowWorld.calls == 1:
                raise httpx.ReadTimeout("")
            return {"ok": True, "data": {"reply": "We sort every customer the same day."}}

    iv = discovery.Interviewer(SlowWorld(), Records(tmp_path), "o-1", "p-1", use_model=False)
    first = asyncio.run(iv.ask("roisin", "What do you want most?"))
    second = asyncio.run(iv.ask("declan", "When is the cut-off?"))
    assert "ReadTimeout" in first and "same day" in second

    class SlowPolicies:
        async def call(self, tool, args=None):
            raise httpx.ReadTimeout("")

    assert asyncio.run(discovery._read_policies(SlowPolicies())) == []


def test_returns_desk_is_a_returns_client_not_any_return():
    assert discovery.is_returns_desk("Halden Trail returns desk")
    assert discovery.is_returns_desk("the returns policy (version 1, rules R1-R12)")
    assert discovery.is_returns_desk("refunds and return labels live in payments")
    assert not discovery.is_returns_desk("Customers write to us to skip, pause, cancel, change addresses")
    assert not discovery.is_returns_desk('{"description": "returns the order record"}')
