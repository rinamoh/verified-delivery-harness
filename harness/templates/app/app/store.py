"""The app's own small database: approvals that are waiting, approvals already granted, model calls."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


class AppStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
        self._db.execute("PRAGMA journal_mode=WAL")  # two versions run side by side during a switch
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS pending (approval_id TEXT PRIMARY KEY, seed TEXT, tool TEXT, args TEXT,
                                            delivery TEXT, at REAL);
        CREATE TABLE IF NOT EXISTS approved (k TEXT PRIMARY KEY, at REAL);
        CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, at REAL);
        CREATE TABLE IF NOT EXISTS handled (seed TEXT PRIMARY KEY, result TEXT, version TEXT, at REAL);
        CREATE TABLE IF NOT EXISTS model_calls (at REAL, model TEXT, input_tokens INT, output_tokens INT, seconds REAL);
        """)

    @staticmethod
    def _k(seed: str, tool: str, args: dict[str, Any]) -> str:
        return json.dumps([seed, tool, {k: v for k, v in args.items() if k != "idempotency_key"}], sort_keys=True)

    def add_pending(self, approval_id: str, seed: str, tool: str, args: dict[str, Any], d: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO pending VALUES (?,?,?,?,?,?)",
                             (approval_id, seed, tool, json.dumps(args), json.dumps(d), time.time()))

    def take_pending(self, approval_id: str) -> tuple[str, str, dict[str, Any], dict[str, Any]] | None:
        """Remove and return the waiting action; a second approval.decided for the same id finds nothing."""
        with self._lock:
            r = self._db.execute("SELECT seed, tool, args, delivery FROM pending WHERE approval_id=?",
                                 (approval_id,)).fetchone()
            if r is None:
                return None
            self._db.execute("DELETE FROM pending WHERE approval_id=?", (approval_id,))
        return r[0], r[1], json.loads(r[2]), json.loads(r[3])

    def mark_approved(self, seed: str, tool: str, args: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO approved VALUES (?,?)", (self._k(seed, tool, args), time.time()))

    def approved(self, seed: str, tool: str, args: dict[str, Any]) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM approved WHERE k=?", (self._k(seed, tool, args),)).fetchone() is not None

    def seen(self, event_id: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM events WHERE id=?", (event_id,)).fetchone() is not None

    def first_time(self, event_id: str) -> bool:
        with self._lock:
            return self._db.execute("INSERT OR IGNORE INTO events VALUES (?,?)", (event_id, time.time())).rowcount == 1

    def log_model(self, reply: Any) -> None:
        with self._lock:
            self._db.execute("INSERT INTO model_calls VALUES (?,?,?,?,?)",
                             (time.time(), reply.model, reply.input_tokens, reply.output_tokens, reply.seconds))

    def handled(self, seed: str) -> dict[str, Any] | None:
        """The answer already given for this ticket, if any (a repeat or re-delivery gets the same answer)."""
        with self._lock:
            r = self._db.execute("SELECT result FROM handled WHERE seed=?", (seed,)).fetchone()
        return json.loads(r[0]) if r else None

    def remember(self, seed: str, result: dict[str, Any], version: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO handled VALUES (?,?,?,?)",
                             (seed, json.dumps(result), version, time.time()))

    def work_log(self, limit: int = 60) -> list[dict[str, Any]]:
        """What this product did, newest last: the facts a daily summary is written from."""
        with self._lock:
            rows = self._db.execute("SELECT seed, result, version, at FROM handled ORDER BY at DESC LIMIT ?",
                                    (limit,)).fetchall()
        return [{"ticket": r[0].split("|")[0], **json.loads(r[1]), "version": r[2]} for r in reversed(rows)]
