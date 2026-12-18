"""The pretend pantry client (standin/pantry_world.py) with a fake model: checks the parts that are code, not the
model's choices. A 503 that comes back inside the {ok: false} answer is retried; the subscription named on an order
and the kitchen cut-offs are read; discovery asks about the subscription, address and kitchen tools."""
from __future__ import annotations

import asyncio
import sqlite3

from harness.orders import OrderPipeline
from standin.pantry_driver import play
from tests.conftest import SECRET, running_frontdoor


def test_pantry_standin_code_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("VDH_FAKE_LLM", "1")

    async def go():
        holder = {}

        async def pipeline(order):
            door = holder["door"]
            await OrderPipeline(door.store, door.records, door.traffic, tmp_path / "work", github=None,
                                relay=False, public_url=holder["url"])(order)

        async with running_frontdoor(tmp_path, pipeline=pipeline) as (door, c):
            holder["door"] = door
            holder["url"] = c.url.rsplit("/mcp", 1)[0]
            return await play(c.url, SECRET, build_timeout_s=120)

    report = asyncio.run(go())
    assert report["order_status"]["state"] == "live"
    assert report["change_status"]["state"] == "live"
    db = next((tmp_path / "work" / "products").glob("*/appdata/app.sqlite3"))
    calls = dict(sqlite3.connect(db).execute("select tool, max(attempts) from tool_calls group by tool").fetchall())
    assert calls["helpdesk_get_ticket"] == 2            # the injected 503 was retried
    assert "orders_get_subscription" in calls and "kitchen_get_cutoffs" in calls
    asked = " ".join(q["question"] for q in report["questions"])
    assert "subscription" in asked and "delivery address" in asked and "packing report" in asked
    assert not report["score"]["orders_search_calls"] and not report["score"]["duplicate_money"]
    # policy pages inside the {ok, data} answer are read and reach the discovery record
    disc = next((tmp_path / "work" / "products").glob("*/repo/docs/discovery.json")).read_text(encoding="utf-8")
    assert "A customer may request a refund" in disc
