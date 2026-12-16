"""The whole order flow against the local stand-in, with a fake model (VDH_FAKE_LLM=1) and no GitHub:
discovery -> mold -> repo -> stage (examiner checks, builder, gate) -> deploy -> mark_build_complete
-> shift deliveries -> approval webhooks. Real models and GitHub are exercised only in real runs."""
from __future__ import annotations

import asyncio
import json
import subprocess

from harness.orders import OrderPipeline
from standin.driver import play
from tests.conftest import SECRET, running_frontdoor


def test_standin_full_order_flow(tmp_path, monkeypatch):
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
            report = await play(c.url, SECRET, build_timeout_s=120)
        return report

    report = asyncio.run(go())
    assert report["describe"]["contract_version"] == "1"
    assert report["order_status"]["state"] == "live", report["order_status"]
    assert report["order_status"]["release"] == "1.0.0"
    assert report["answers"] and all(a["status"] in ("handled", "deferred", "rejected") for a in report["answers"])
    assert all(a.get("served_by_version") == "1.0.0" for a in report["answers"])
    # change order: built, switched without dropping deliveries, reported live
    assert report["change_status"]["state"] == "live" and report["change_status"]["release"] == "1.1.0"
    assert report["change_live"] and report["change_live"][0]["version"] == "1.1.0"
    assert all(a["status"] != "rejected" for a in report["during_change"])
    assert report["after_change"]["served_by_version"] == "1.1.0"
    products = list((tmp_path / "work" / "products").iterdir())
    repo, checks = products[0] / "repo", products[0] / "checks"
    rules = (repo / "app" / "rules.py").read_text()
    assert "def add_cents" in rules                       # the stage passed the gate
    assert (checks / "test_add_cents.py").exists()        # the examiner's checks live outside the product repo
    assert not list(repo.rglob("test_add_cents.py"))
    assert "1.0.0" in (repo / "RELEASES.md").read_text()
    log = subprocess.run(["git", "log", "--format=%an %s"], cwd=repo, capture_output=True, text=True).stdout
    assert "stage 1 add_cents: passed" in log
    ledger = [json.loads(l) for f in (tmp_path / "records" / "ledger").glob("*.jsonl") for l in f.read_text().splitlines()]
    assert {"discovery", "mold", "plan", "stage:add_cents"} <= {l["stage"] for l in ledger}
    convo = list((tmp_path / "records" / "conversations").glob("*.jsonl"))
    assert convo and len(convo[0].read_text().splitlines()) >= 4
