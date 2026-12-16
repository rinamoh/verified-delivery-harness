"""The harness's memory: one SQLite file.

Why a database and not Python variables: "the same request_id twice returns the
first result and changes nothing" must hold even if the harness restarts, and
while two versions of an app run side by side during a change-over. Both
versions are reached through this one front door, so this one table is the
single source of truth for which request ids were already answered.

Tables
  orders      every submit_order, with its state for order_status
  products    one row per product, with the version that is live now
  versions    every version of every product that was started, and its state
  deliveries  every deliver call: request id, state, result, which version served it
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
-- Every signed message we have acted on, by webhook-id, with the answer we gave,
-- so a retry with the same id gets the same answer and nothing is done twice.
CREATE TABLE IF NOT EXISTS seen_messages (
  webhook_id  TEXT PRIMARY KEY,
  status      INTEGER,
  body        BLOB,
  at          REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
  order_id      TEXT PRIMARY KEY,
  run_id        TEXT,
  kind          TEXT NOT NULL,            -- new_product | change
  product_id    TEXT NOT NULL,
  client_name   TEXT,
  request_text  TEXT,
  world_json    TEXT,                     -- {mcp_url, factory_token, app_token, webhook_secret, inbound_url, inbound_secret, expires_at}
  virtual_now   TEXT,
  model_gateway_json TEXT,
  state         TEXT NOT NULL,            -- queued | discovering | building | testing | deploying | live | failed
  stage         TEXT,
  note          TEXT,
  release_json  TEXT,
  created_at    REAL NOT NULL,
  updated_at    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
  product_id    TEXT PRIMARY KEY,
  client_name   TEXT,
  live_version  TEXT,
  created_at    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
  product_id    TEXT NOT NULL,
  version       TEXT NOT NULL,
  commit_sha    TEXT,
  base_url      TEXT,                     -- where this version's process listens
  state         TEXT NOT NULL,            -- starting | healthy | live | retired | failed
  started_at    REAL NOT NULL,
  live_from     REAL,
  live_until    REAL,
  PRIMARY KEY (product_id, version)
);
CREATE TABLE IF NOT EXISTS deliveries (
  request_id         TEXT PRIMARY KEY,
  product_id         TEXT NOT NULL,
  kind               TEXT,
  virtual_now        TEXT,
  payload_json       TEXT,
  state              TEXT NOT NULL,       -- in_progress | done
  result_json        TEXT,
  served_by_version  TEXT,
  received_at        REAL NOT NULL,
  answered_at        REAL,
  repeats            INTEGER NOT NULL DEFAULT 0
);
"""


class Store:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)

    # ---------- signed messages (never act twice on one webhook-id) ----------
    def seen_answer(self, webhook_id: str) -> tuple[int, bytes] | None:
        with self._lock:
            r = self._db.execute("SELECT status, body FROM seen_messages WHERE webhook_id=? AND status IS NOT NULL",
                                 (webhook_id,)).fetchone()
        return (r["status"], r["body"]) if r else None

    def save_answer(self, webhook_id: str, status: int, body: bytes) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO seen_messages (webhook_id, status, body, at) VALUES (?,?,?,?)",
                             (webhook_id, status, body, time.time()))

    # ---------- orders ----------
    def add_order(self, o: dict[str, Any]) -> bool:
        """Insert an order. Returns False if this order_id was already seen in the same run (the same order twice
        is one order). Sim Hours reuses order ids across runs of one scenario ("check-order-1" in every
        contract-check run), so an order_id from a *different* run is a new order: the old row is replaced.
        Before 16 Dec this was keyed on order_id alone, and a second run's order was answered "accepted" and
        never built."""
        now = time.time()
        with self._lock:
            old = self._db.execute("SELECT run_id FROM orders WHERE order_id=?", (o["order_id"],)).fetchone()
            if old is not None and o.get("run_id") and old["run_id"] and old["run_id"] != o.get("run_id"):
                self._db.execute("DELETE FROM orders WHERE order_id=?", (o["order_id"],))
            cur = self._db.execute(
                "INSERT OR IGNORE INTO orders (order_id, run_id, kind, product_id, client_name, request_text, world_json,"
                " virtual_now, model_gateway_json, state, stage, note, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (o["order_id"], o.get("run_id"), o["kind"], o["product_id"], o.get("client_name"), o.get("request_text"),
                 json.dumps(o.get("world") or {}), o.get("virtual_now"), json.dumps(o.get("model_gateway")),
                 "queued", None, "accepted", now, now),
            )
            return cur.rowcount == 1

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
        return _order_row(r) if r else None

    def all_orders(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM orders ORDER BY created_at").fetchall()
        return [_order_row(r) for r in rows]

    def version_sha(self, product_id: str, version: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT commit_sha FROM versions WHERE product_id=? AND version=?",
                                 (product_id, version)).fetchone()
        return r["commit_sha"] if r else None

    def set_order_state(self, order_id: str, state: str, stage: str | None = None, note: str | None = None,
                        release: dict[str, Any] | None = None) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE orders SET state=?, stage=COALESCE(?, stage), note=COALESCE(?, note),"
                " release_json=COALESCE(?, release_json), updated_at=? WHERE order_id=?",
                (state, stage, note, json.dumps(release) if release is not None else None, time.time(), order_id),
            )

    # ---------- products and versions ----------
    def ensure_product(self, product_id: str, client_name: str | None) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO products (product_id, client_name, created_at) VALUES (?,?,?)",
                             (product_id, client_name, time.time()))

    def live_version(self, product_id: str) -> str | None:
        with self._lock:
            r = self._db.execute("SELECT live_version FROM products WHERE product_id=?", (product_id,)).fetchone()
        return r["live_version"] if r else None

    def add_version(self, product_id: str, version: str, commit_sha: str | None, base_url: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO versions (product_id, version, commit_sha, base_url, state, started_at)"
                " VALUES (?,?,?,?,?,?)", (product_id, version, commit_sha, base_url, "starting", time.time()))

    def set_version_state(self, product_id: str, version: str, state: str) -> None:
        with self._lock:
            self._db.execute("UPDATE versions SET state=? WHERE product_id=? AND version=?", (state, product_id, version))

    def get_version(self, product_id: str, version: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM versions WHERE product_id=? AND version=?", (product_id, version)).fetchone()
        return dict(r) if r else None

    def switch_live(self, product_id: str, new_version: str) -> str | None:
        """Make new_version live in one transaction. Returns the version that was live before (or None)."""
        now = time.time()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                old = self._db.execute("SELECT live_version FROM products WHERE product_id=?", (product_id,)).fetchone()
                old_v = old["live_version"] if old else None
                self._db.execute("UPDATE products SET live_version=? WHERE product_id=?", (new_version, product_id))
                self._db.execute("UPDATE versions SET state='live', live_from=? WHERE product_id=? AND version=?",
                                 (now, product_id, new_version))
                if old_v and old_v != new_version:
                    self._db.execute("UPDATE versions SET state='retired', live_until=? WHERE product_id=? AND version=?",
                                     (now, product_id, old_v))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return old_v

    # ---------- deliveries (exactly once) ----------
    def claim_delivery(self, d: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        """Try to claim a request_id.

        Returns ("new", None)            first time we see it: the caller must serve it;
                ("done", row)            already answered: return the stored result, change nothing;
                ("in_progress", row)     another call is serving it right now: wait for that result.
        """
        with self._lock:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO deliveries (request_id, product_id, kind, virtual_now, payload_json, state, received_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (delivery_key(d), d["product_id"], d.get("kind"), d.get("virtual_now"), json.dumps(d.get("payload")),
                 "in_progress", time.time()),
            )
            if cur.rowcount == 1:
                return "new", None
            self._db.execute("UPDATE deliveries SET repeats = repeats + 1 WHERE request_id=?", (delivery_key(d),))
            r = self._db.execute("SELECT * FROM deliveries WHERE request_id=?", (delivery_key(d),)).fetchone()
            return r["state"], _delivery_row(r)

    def finish_delivery(self, request_id: str, result: dict[str, Any], served_by_version: str | None) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE deliveries SET state='done', result_json=?, served_by_version=?, answered_at=? WHERE request_id=?",
                (json.dumps(result), served_by_version, time.time(), request_id))

    def release_claim(self, request_id: str) -> None:
        """Forget an unfinished claim (the app could not be reached), so Sim Hours' one retry can serve it."""
        with self._lock:
            self._db.execute("DELETE FROM deliveries WHERE request_id=? AND state='in_progress'", (request_id,))

    def get_delivery(self, request_id: str) -> dict[str, Any] | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM deliveries WHERE request_id=?", (request_id,)).fetchone()
        return _delivery_row(r) if r else None


def delivery_key(d: dict[str, Any]) -> str:
    """Request ids repeat across runs ("CK-1" in every contract-check run); product ids do not (they carry the
    run), so the pair is unique. Stored in the request_id column."""
    return f"{d['product_id']}|{d['request_id']}"


def _order_row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["world"] = json.loads(d.pop("world_json") or "{}")
    d["model_gateway"] = json.loads(d.pop("model_gateway_json") or "null")
    d["release"] = json.loads(d.pop("release_json") or "null")
    return d


def _delivery_row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    d["payload"] = json.loads(d.pop("payload_json") or "null")
    d["result"] = json.loads(d.pop("result_json") or "null")
    return d
