"""Append-only record files that Final 3 grades.

  deliveries/<run_id>.jsonl     one line per delivery served (request id, version, status, time)
  ledger/<product_id>.jsonl     one line per stage run (product, stage, harness, model, tokens, cost, time, outcome, commit)
  conversations/<order_id>.jsonl one line per question asked to the client's people, and the answer

Rule from the brief's gates: a figure with no file behind it scores zero, and a
made-up figure disqualifies. So these files are written at the moment things
happen, never reconstructed afterwards. Each line is one JSON object, so a file
can be appended safely and read line by line.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

_lock = threading.Lock()
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe(name: str | None) -> str:
    return _SAFE.sub("_", name or "unknown")[:120]


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ts)) + f".{int((ts % 1) * 1000):03d}Z"


class Records:
    def __init__(self, root: Path):
        self.root = root
        for d in ("deliveries", "webhooks", "ledger", "conversations"):
            (root / d).mkdir(parents=True, exist_ok=True)

    def _append(self, folder: str, name: str, obj: dict[str, Any]) -> None:
        path = self.root / folder / f"{_safe(name)}.jsonl"
        line = json.dumps(obj, ensure_ascii=False, sort_keys=True)
        with _lock, path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def delivery(self, run_id: str | None, *, request_id: str, product_id: str, kind: str | None,
                 virtual_now: str | None, status: str, served_by_version: str | None, received_at: float,
                 answered_at: float, repeat: bool, summary: str | None = None) -> None:
        self._append("deliveries", run_id or "no-run", {
            "request_id": request_id,
            "product_id": product_id,
            "kind": kind,
            "virtual_now": virtual_now,
            "status": status,
            "served_by_version": served_by_version,
            "received_at": _iso(received_at),
            "answered_at": _iso(answered_at),
            "latency_ms": round((answered_at - received_at) * 1000),
            "repeat": repeat,
            "summary": summary,
        })

    def stage_run(self, *, product_id: str, order_id: str, run_id: str | None, stage: str, harness: str, model: str,
                  input_tokens: int, output_tokens: int, cost_usd: float, started_at: float, ended_at: float,
                  outcome: str, commit_sha: str | None, issue: str | None = None, note: str | None = None) -> None:
        self._append("ledger", product_id, {
            "product_id": product_id,
            "order_id": order_id,
            "run_id": run_id,
            "stage": stage,
            "harness": harness,
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
            "started_at": _iso(started_at),
            "ended_at": _iso(ended_at),
            "seconds": round(ended_at - started_at, 3),
            "outcome": outcome,
            "commit_sha": commit_sha,
            "issue": issue,
            "note": note,
        })

    def webhook(self, run_id: str | None, *, webhook_id: str, product_id: str, event_type: str | None,
                event_id: str | None, outcome: str, served_by_version: str | None, received_at: float,
                answered_at: float) -> None:
        """One line per webhook Sim Hours sent to a product (approval.decided, refund.settled)."""
        self._append("webhooks", run_id or "no-run", {
            "webhook_id": webhook_id,
            "product_id": product_id,
            "type": event_type,
            "event_id": event_id,
            "outcome": outcome,               # forwarded | duplicate | rejected | app_error
            "served_by_version": served_by_version,
            "received_at": _iso(received_at),
            "answered_at": _iso(answered_at),
        })

    def order(self, order: dict[str, Any]) -> None:
        """Exactly what Sim Hours sent in submit_order, with tokens and secrets hidden (orders/<order_id>.json)."""
        from .relay import redact
        d = self.root / "orders"
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{_safe(order.get('order_id'))}.json"
        if not path.exists():
            path.write_text(json.dumps(redact(order), indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    def question(self, *, order_id: str, product_id: str, persona_id: str, question: str, answer: str,
                 asked_at: float, number: int) -> None:
        self._append("conversations", order_id, {
            "order_id": order_id,
            "product_id": product_id,
            "number": number,
            "persona_id": persona_id,
            "question": question,
            "answer": answer,
            "asked_at": _iso(asked_at),
        })
