"""Practice run on the pretend PantryLoop client with the REAL models from .env. TEST TOOL ONLY.

    python -m standin.pantry_practice

Everything it writes goes under practice/ (ignored by git): its own store, product repo, ledger and
conversations, so nothing here mixes with the records Final 3 grades. No GitHub, no relay, no Sim Hours.
It uses the same model keys as a real run, so it spends free-tier requests from the same daily quota.
The score compares the end state with ChatGPT's answer key: clues to look at, not proof.
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from pathlib import Path

import uvicorn

from harness import config
from harness.config import Settings
from harness.frontdoor import FrontDoor
from harness.orders import OrderPipeline
from harness.records import Records
from harness.store import Store
from harness.traffic import Traffic, free_port
from standin.pantry_driver import play

OUT = Path("practice")


async def main() -> None:
    config.load_dotenv()
    # No GitHub in practice: without these the pipeline keeps product repos local (18 Dec: the first practice run
    # made real repos in the org, because OrderPipeline sets GitHub up from the environment by itself).
    for k in [k for k in os.environ if k.startswith("VDH_GITHUB_")]:
        os.environ.pop(k)
    run = OUT / time.strftime("run-%Y%m%d-%H%M%S")
    secret = "whsec_" + __import__("base64").b64encode(secrets.token_bytes(32)).decode()
    settings = Settings(endpoint_secret=secret, port=free_port(), workdir=run / "work",
                        records_dir=run / "records", deliver_deadline_s=60.0)
    settings.workdir.mkdir(parents=True, exist_ok=True)
    store, records = Store(settings.db_path), Records(settings.records_dir)
    traffic = Traffic(store, health_timeout_s=60)
    holder: dict = {}

    async def pipeline(order):
        await OrderPipeline(store, records, traffic, settings.workdir, github=None, relay=False,
                            public_url=holder["url"])(order)

    door = FrontDoor(settings, store, records, traffic, pipeline, harnesses=["practice"], models=["from .env"])
    server = uvicorn.Server(uvicorn.Config(door.asgi_app(), host="127.0.0.1", port=settings.port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    holder["url"] = f"http://127.0.0.1:{settings.port}"
    t0 = time.monotonic()
    try:
        report = await play(f"http://127.0.0.1:{settings.port}/mcp", secret, build_timeout_s=1800)
    finally:
        await traffic.stop_all()
        server.should_exit = True
        await task
    (run / "report.json").write_text(json.dumps(report, indent=1, default=str))
    s = report.get("score") or {}
    print(f"\nPractice run folder: {run}   ({round(time.monotonic() - t0)} s)")
    print(f"build: {report.get('order_status', {}).get('state')}   change: "
          f"{(report.get('change_status') or {}).get('state')}   stopped: {report.get('stopped')}")
    if s:
        print(f"rows matching the answer key: {s['passed']} of {s['of']}   questions asked: {s['questions_asked']}")
        print(f"hidden rules heard: {s['hidden_rules_heard']}   missed: {s['hidden_rules_missed']}")
        print(f"orders_search calls: {len(s['orders_search_calls'])}   duplicate money: {s['duplicate_money']}")
        for r in s["rows"]:
            print(("ok   " if r["ok"] else "MISS ") + r["request_id"] + "  " + "; ".join(r["problems"])[:200])
    print(f"\nSend Claude: {run / 'report.json'}")


if __name__ == "__main__":
    asyncio.run(main())
