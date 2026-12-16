"""v5.4: fixes found in contract-check run 1 (score 58)."""

import sys
from pathlib import Path

from harness.discovery import _people
from harness.orders import merge_delta, quick_change

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness" / "templates" / "app"))
from app.engine import _seed, _status  # noqa: E402


def test_people_found_under_data_and_brief_data():
    sam = {"id": "sam", "display_name": "Sam", "role": "shop-owner", "suggested_questions": []}
    assert _people({"ok": True, "data": {"personas": [sam]}})[0]["id"] == "sam"
    assert _people({"brief": {"data": {"personas": [sam]}}})[0]["id"] == "sam"
    assert _people({"data": {}}) == []


def test_change_is_a_rule_at_once_and_reads_a_dollar_limit():
    old = {"rules": [{"id": "ORDER", "then": "refund"}], "approval": {"limit_cents": 25000, "channel": "refund-approvals"}}
    new = quick_change(old, "From now on refunds over $150 need approval.", "co-1")
    assert new["rules"][-1]["source"] == "change:co-1"
    assert new["approval"]["limit_cents"] == 15000 and old["approval"]["limit_cents"] == 25000
    plain = quick_change(old, "From now on, post every refund in #approvals too.", "co-2")
    assert plain["approval"]["limit_cents"] == 25000
    merged = merge_delta(plain, {"rules": [{"id": "C1", "then": "teamchat_post to approvals after each refund"}],
                                 "approval": {}}, "co-2")
    assert [r["id"] for r in merged["rules"]][-1] == "C1"


def test_status_uses_the_tool_enum():
    schema = {"properties": {"status": {"enum": ["open", "pending", "resolved", "escalated"]}}}
    assert _status("solved", schema) == "resolved"
    assert _status("with_person", schema) == "escalated"
    assert _status("waiting_on_customer", schema) == "pending"
    assert _status("solved", {}) == "solved"


def test_repeat_has_the_same_seed():
    a = {"kind": "ticket.created", "payload": {"ticket_id": "CK-1", "order_id": "CKO-1"}}
    b = {"kind": "ticket.created", "payload": {"ticket_id": "CK-1", "order_id": "CKO-1", "repeat_of": "x"}}
    assert _seed(a) == _seed(b)
    s1 = {"kind": "schedule.daily_summary", "payload": {"day": "2026-01-05"}}
    s2 = {"kind": "schedule.daily_summary", "payload": {"day": "2026-01-05", "repeat_of": "y"}}
    assert _seed(s1) == _seed(s2)


def test_restart_resumes_unfinished_orders_of_open_runs(tmp_path):
    import asyncio

    from harness.frontdoor import FrontDoor
    from harness.records import Records
    from harness.store import Store
    from harness.traffic import Traffic
    from harness.config import Settings

    settings = Settings(endpoint_secret="whsec_eA==", workdir=tmp_path / "w", records_dir=tmp_path / "r")
    settings.workdir.mkdir(parents=True)
    store = Store(settings.db_path)
    ran: list[str] = []

    async def pipeline(order):
        ran.append(order["order_id"])
        store.set_order_state(order["order_id"], "live", stage="shift")

    def order(oid, expires):
        return {"order_id": oid, "run_id": "r", "kind": "new_product", "product_id": f"p-{oid}", "client_name": "c",
                "request_text": "t", "virtual_now": "2026-01-05T09:00:00Z", "model_gateway": None,
                "world": {"mcp_url": "https://simhours.example/api/mcp", "factory_token": "f", "app_token": "a",
                          "expires_at": expires}}

    for o in (order("open", "2099-01-01T00:00:00Z"), order("old", "2020-01-01T00:00:00Z")):
        store.add_order(o)
        store.set_order_state(o["order_id"], "building", stage="stages x3")

    async def go():
        door = FrontDoor(settings, store, Records(settings.records_dir), Traffic(store), pipeline,
                         harnesses=["t"], models=["m"])
        lines = await door.resume()
        await asyncio.sleep(0.1)
        return lines

    lines = asyncio.run(go())
    assert ran == ["open"] and lines == ["resumed order open"]
