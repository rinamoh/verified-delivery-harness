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
    rel = next(l for l in ledger if l["stage"] == "release")
    assert rel["commit_sha"] == report["score"]["build_complete"][0]["release"]["commit_sha"]  # release commit is ledgered
    disc = next(l for l in ledger if l["stage"] == "discovery")
    assert disc["model"] != "" and disc["input_tokens"] > 0    # the follow-up model call is counted
    # planted bugs: run after the release, recorded in the checks repo and the ledger
    import time
    for _ in range(100):  # it runs in the background after the release
        if (checks / "mutants" / "1.0.0.json").exists():
            break
        time.sleep(0.2)
    bugs = json.loads((checks / "mutants" / "1.0.0.json").read_text())
    assert bugs["planted"] >= 1 and bugs["caught"] >= 1 and "add_cents" in bugs["helpers"]
    time.sleep(0.5)  # the ledger line is written right after the record
    ledger = [json.loads(l) for f in (tmp_path / "records" / "ledger").glob("*.jsonl") for l in f.read_text().splitlines()]
    planted = [l for l in ledger if l["stage"] == "planted-bugs"]
    assert planted and planted[0]["outcome"] == "done" and planted[0]["commit_sha"]
    assert not list(repo.rglob("mutants"))                # never in the product repo
    convo = list((tmp_path / "records" / "conversations").glob("*.jsonl"))
    assert convo and len(convo[0].read_text().splitlines()) >= 4
