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

    for o in (order("open", "2099-01-01T00:00:00Z"), order("old", "2020-01-01T00:00:00Z"),
              order("fail", "2099-01-01T00:00:00Z")):
        store.add_order(o)
        store.set_order_state(o["order_id"], "building", stage="stages x3")
    store.set_order_state("fail", "failed", stage="repo", note="ReadTimeout")

    async def go():
        door = FrontDoor(settings, store, Records(settings.records_dir), Traffic(store), pipeline,
                         harnesses=["t"], models=["m"])
        lines = await door.resume()
        await asyncio.sleep(0.1)
        return lines

    lines = asyncio.run(go())
    assert sorted(ran) == ["fail", "open"] and sorted(lines) == ["resumed order fail", "resumed order open"]


def test_same_order_id_in_a_new_run_is_a_new_order(tmp_path):
    from harness.frontdoor import _product_id_for
    from harness.store import Store

    store = Store(tmp_path / "h.sqlite3")
    o = {"order_id": "check-order-1", "run_id": "run-a", "kind": "new_product", "product_id": "p-a",
         "client_name": "c", "request_text": "t", "world": {}}
    assert store.add_order(o) is True
    assert store.add_order(o) is False  # same run, same order: one order (Check contract)
    assert store.add_order({**o, "run_id": "run-b", "product_id": "p-b"}) is True  # next run: build again
    assert store.get_order("check-order-1")["run_id"] == "run-b"
    a = _product_id_for("Contract check shop", "check-order-1", "01a27dae-bef0-71fd-aae1-4350c6e5d3c3")
    b = _product_id_for("Contract check shop", "check-order-1", "01a27dbf-0000-7000-8000-000000abc123")
    assert a != b and a.startswith("contract-check-shop-")


def test_same_request_id_in_two_products_is_two_deliveries(tmp_path):
    from harness.store import Store

    store = Store(tmp_path / "h.sqlite3")
    d = {"product_id": "p-a", "request_id": "CK-1", "kind": "ticket.created", "payload": {}}
    assert store.claim_delivery(d)[0] == "new"
    assert store.claim_delivery(d)[0] == "in_progress"
    assert store.claim_delivery({**d, "product_id": "p-b"})[0] == "new"


def test_money_key_ignores_wording_and_model_keys():
    from app.engine import _key
    a = _key("CK-2|CKO-2", "payments_refund", {"order_id": "CKO-2", "amount": 500, "reason": "x",
                                               "idempotency_key": "idempotency-ck-2-refund"})
    b = _key("CK-2|CKO-2", "payments_refund", {"order_id": "CKO-2", "amount": 500, "reason": "another wording",
                                               "idempotency_key": "refund-CKO-2-500-20260105"})
    assert a == b
    assert a != _key("CK-2|CKO-2", "payments_refund", {"order_id": "CKO-2", "line_id": "L2", "amount": 500})


def test_change_never_deletes_a_rule_halden_run1():
    """Halden run 1: the change's "replaces" deleted R1 and R2, so late returns lost store credit."""
    mold = {"rules": [{"id": "R1", "when": "within 30 days", "then": "full refund"},
                      {"id": "R2", "when": "day 31 to 60", "then": "store credit or exchange"}],
            "approval": {"limit_cents": 25000}}
    delta = {"rules": [{"id": "R1_holiday", "when": "delivered Nov 15 to Dec 31", "then": "45 days full refund"},
                       {"id": "R2_holiday", "when": "late returns", "then": "10% bonus on store credit"}],
             "replaces": ["R1", "R2"]}
    out = merge_delta(mold, delta, "halden-change-1")
    ids = [r["id"] for r in out["rules"]]
    assert ids[:2] == ["R1", "R2"] and "R1_holiday" in ids and "R2_holiday" in ids
    assert out["rules"][1]["then"] == "store credit or exchange" and "Still in force" in out["rules"][1]["note"]
