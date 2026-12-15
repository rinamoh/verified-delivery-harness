"""The local Sim Hours stand-in works end to end with the front door (contract check + order up to discovery)."""
from __future__ import annotations

import asyncio
import json

from harness.orders import OrderPipeline
from standin.driver import play
from tests.conftest import SECRET, running_frontdoor


def test_standin_contract_check_and_order_reach_the_harness(tmp_path):
    async def go():
        holder = {}

        async def pipeline(order):
            await OrderPipeline(holder["door"].store, holder["door"].records, holder["door"].traffic,
                                tmp_path / "work")(order)

        async with running_frontdoor(tmp_path, pipeline=pipeline) as (door, c):
            holder["door"] = door
            report = await play(c.url, SECRET, build_timeout_s=20)
        assert report["describe"]["contract_version"] == "1"
        assert report["describe_seconds"] < 5 and report["submit_order_seconds"] < 10
        assert report["order_status"]["state"] == "failed"
        assert "brief saved" in report["order_status"]["note"]
        briefs = list((tmp_path / "work" / "products").glob("*/brief-*.json"))
        assert len(briefs) == 1
        brief = json.loads(briefs[0].read_text())
        assert brief["client_name"] == "Halden Trail" and len(brief["people"]) == 4
    asyncio.run(go())
