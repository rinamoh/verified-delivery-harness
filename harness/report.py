"""RESULTS.md figures, computed from the record files only (Final 3: "the figures follow from the records").

Usage, from the harness repo:   python -m harness.report > RESULTS-figures.md
Reads ledger/*.jsonl and deliveries/*.jsonl in the current folder (or VDH_RECORDS_DIR) and prints Markdown
tables: cost and time per stage, per accepted change and per delivery, per product and per run. Nothing is
typed by hand, so every number can be re-derived by running this again on the same files.

Cost: every model ran on a free tier with our own keys, so the ledger's cost_usd is 0.0 on every line. Tokens are
reported beside it so a reader can price them at any rate.
"""

from __future__ import annotations

import json
import os
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


def _lines(folder: Path) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for f in sorted(folder.glob("*.jsonl")):
        rows = []
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
        out[f.stem] = rows
    return out


def _stage_kind(stage: str) -> str:
    return "build stage" if stage.startswith("stage:") else stage


def _pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    k = min(len(xs) - 1, max(0, round(p / 100 * (len(xs) - 1))))
    return xs[k]


def stage_table(ledger: dict[str, list[dict[str, Any]]]) -> list[str]:
    out = ["| Product | Run | Stage | Lines | Outcomes | Seconds (sum) | Input tokens | Output tokens | Cost (USD) |",
           "| --- | --- | --- | ---: | --- | ---: | ---: | ---: | ---: |"]
    for product, rows in ledger.items():
        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            groups[(str(r.get("run_id") or "-"), _stage_kind(str(r.get("stage"))))].append(r)
        for (run, kind), rs in groups.items():
            outcomes = defaultdict(int)
            for r in rs:
                outcomes[str(r.get("outcome"))] += 1
            out.append(f"| {product} | {run[-6:]} | {kind} | {len(rs)} | "
                       f"{', '.join(f'{k} {v}' for k, v in sorted(outcomes.items()))} | "
                       f"{sum(float(r.get('seconds') or 0) for r in rs):.1f} | "
                       f"{sum(int(r.get('input_tokens') or 0) for r in rs)} | "
                       f"{sum(int(r.get('output_tokens') or 0) for r in rs)} | "
                       f"{sum(float(r.get('cost_usd') or 0) for r in rs):.2f} |")
    return out


def change_table(ledger: dict[str, list[dict[str, Any]]]) -> list[str]:
    out = ["| Product | Run | Change order | Model edit (s) | Switch and report (s) | Live after (s, from the note) | Commit |",
           "| --- | --- | --- | ---: | ---: | ---: | --- |"]
    for product, rows in ledger.items():
        by_order: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        for r in rows:
            if str(r.get("stage")) in ("change-mold", "change-live"):
                by_order[str(r.get("order_id"))][str(r["stage"])] = r
        for oid, st in by_order.items():
            m, live = st.get("change-mold"), st.get("change-live")
            ms = float(m.get("seconds") or 0) if m else 0.0
            ls = float(live.get("seconds") or 0) if live else 0.0
            run = str((m or live or {}).get("run_id") or "-")
            sha = str((live or {}).get("commit_sha") or "")[:8] or "none"
            m_live = re.search(r"live ([\d.]+)s after", str((live or {}).get("note") or ""))
            total = m_live.group(1) if m_live else "-"
            out.append(f"| {product} | {run[-6:]} | {oid} | {ms:.1f} | {ls:.1f} | {total} | {sha} |")
    return out


def delivery_table(deliveries: dict[str, list[dict[str, Any]]]) -> list[str]:
    out = ["| Run | Deliveries | Same request_id again | handled | deferred | rejected | Median ms | 90th pct ms | Max ms | Versions |",
           "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for run, rows in deliveries.items():
        first = [r for r in rows if not r.get("repeat")]
        lat = [float(r.get("latency_ms") or 0) for r in first]
        st = defaultdict(int)
        for r in rows:
            st[str(r.get("status"))] += 1
        versions = sorted({str(r.get("served_by_version")) for r in rows if r.get("served_by_version")})
        out.append(f"| {run} | {len(rows)} | {len(rows) - len(first)} | {st['handled']} | {st['deferred']} | "
                   f"{st['rejected']} | {statistics.median(lat) if lat else 0:.0f} | {_pct(lat, 90):.0f} | "
                   f"{max(lat) if lat else 0:.0f} | {', '.join(versions) or '-'} |")
    return out


def main() -> None:
    root = Path(os.environ.get("VDH_RECORDS_DIR", ".")).resolve()
    ledger, deliveries = _lines(root / "ledger"), _lines(root / "deliveries")
    print("<!-- generated by `python -m harness.report` from ledger/ and deliveries/; do not edit by hand -->")
    print("\n### Cost and time per stage\n")
    print("\n".join(stage_table(ledger)))
    print("\n### Each accepted change order\n")
    print("\n".join(change_table(ledger)))
    print("\n### Deliveries per run (latency is first answers only; repeats are answered from storage)\n")
    print("\n".join(delivery_table(deliveries)))


if __name__ == "__main__":
    sys.exit(main())
