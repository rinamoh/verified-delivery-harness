"""What happens to an order after submit_order accepts it (brief items 2 to 8).

The order moves through the states that order_status reports:
  queued -> discovering -> building -> testing -> deploying -> live   (or failed)

Status on 14 Dec: only the first part is built. Discovery reads the brief and
saves it; the stages after it (the questions to people, the mold, the stage loop
with coding agents, the examiner's checks, the gate, deployment) are built next
and plug in here. Until then an order stops with a clear "failed" note, which
order_status reports, instead of pretending to be live.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .records import Records
from .traffic import Traffic
from .store import Store
from .world import WorldClient


class OrderPipeline:
    def __init__(self, store: Store, records: Records, traffic: Traffic, workdir: Path):
        self.store = store
        self.records = records
        self.traffic = traffic
        self.workdir = workdir

    def product_dir(self, product_id: str) -> Path:
        d = self.workdir / "products" / product_id
        d.mkdir(parents=True, exist_ok=True)
        return d

    async def __call__(self, order: dict[str, Any]) -> None:
        oid = order["order_id"]
        if not _real_world(order["world"].get("mcp_url", "")):
            # During Check contract the world address is synthetic (Factory contract guide): do no background work.
            self.store.set_order_state(oid, "queued", stage="contract_check",
                                       note="synthetic world address; no background work")
            return
        world = WorldClient(order["world"]["mcp_url"], order["world"]["factory_token"])
        try:
            self.store.set_order_state(oid, "discovering", stage="brief", note="reading the world brief")
            # view: the brief, the people (id, name, role), virtual time and phase.
            brief = await world.call("view")
            (self.product_dir(order["product_id"]) / f"brief-{oid}.json").write_text(
                json.dumps(brief, indent=2, ensure_ascii=False))
            # Next: discovery questions -> mold; stage loop; examiner checks; gate; deploy; mark_build_complete.
            self.store.set_order_state(oid, "failed", stage="discovery",
                                       note="brief saved; discovery questions and build stages are not built yet")
        finally:
            await world.close()


def _real_world(mcp_url: str) -> bool:
    """A real Sim Hours world is https. Plain http is allowed only for our local stand-in."""
    return mcp_url.startswith("https://") or mcp_url.startswith(("http://127.0.0.1", "http://localhost"))
