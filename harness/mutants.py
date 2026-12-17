"""Planted bugs: does each helper's check file catch a wrong version of it? (Final 3, "Checks and gate":
"a record shows which planted bugs the checks caught". The idea is mutation testing, DeMillo et al. 1978.)

Plain words: after a release, for every helper that passed the gate, the harness makes a few small wrong
copies of it (a "mutant": `<` becomes `<=`, `+` becomes `-`, 30 becomes 31, `and` becomes `or`...). Each copy
goes into a scratch folder with the other helpers unchanged, and the examiner's checks for that helper are run
against it. A check that fails on the wrong copy "caught" the planted bug. One that still passes did not:
either the checks have a hole, or the change made no difference (an "equivalent" mutant). Both are recorded,
never hidden.

Where it runs: after mark_build_complete, in the background, one pytest at a time, so it cannot delay the
release or the shift. Where it is written: `mutants/<version>.json` in the CHECKS repo (outside the builders'
reach) and one ledger line, stage "planted-bugs". It changes nothing in the app.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

from .build import run_checks, write_rules

PER_HELPER = 6  # mutants tried per helper: enough to show the checks bite, small enough to finish in minutes

_SWAP_CMP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq,
             ast.NotEq: ast.Eq}
_SWAP_BIN = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}
_STAGE = re.compile(r"^# --- stage: (\w+) ---\n", re.M)


def helper_blocks(rules_text: str) -> dict[str, str]:
    """The helpers that passed the gate, read back from the released app/rules.py."""
    parts = _STAGE.split(rules_text)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def _points(tree: ast.AST) -> list[tuple[str, ast.AST]]:
    """Every place a bug can be planted, in source order. Strings (the @helper doc) are never touched."""
    pts: list[tuple[str, ast.AST]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            pts += [("cmp", node)] if any(type(o) in _SWAP_CMP for o in node.ops) else []
        elif isinstance(node, ast.BinOp) and type(node.op) in _SWAP_BIN:
            pts.append(("bin", node))
        elif isinstance(node, ast.BoolOp):
            pts.append(("bool", node))
        elif isinstance(node, ast.Constant) and type(node.value) in (int, float) and not isinstance(node.value, bool):
            pts.append(("num", node))
    return sorted(pts, key=lambda p: (getattr(p[1], "lineno", 0), getattr(p[1], "col_offset", 0)))


def mutate(code: str, k: int) -> tuple[str, str] | None:
    """The k-th planted bug in this code: (new code, what was changed), or None if there is no k-th place."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    pts = _points(tree)
    if k >= len(pts):
        return None
    kind, node = pts[k]
    line = getattr(node, "lineno", "?")
    if kind == "cmp":
        i = next(i for i, o in enumerate(node.ops) if type(o) in _SWAP_CMP)  # type: ignore[attr-defined]
        old = type(node.ops[i])  # type: ignore[attr-defined]
        node.ops[i] = _SWAP_CMP[old]()  # type: ignore[attr-defined]
        what = f"line {line}: {old.__name__} -> {_SWAP_CMP[old].__name__}"
    elif kind == "bin":
        old = type(node.op)  # type: ignore[attr-defined]
        node.op = _SWAP_BIN[old]()  # type: ignore[attr-defined]
        what = f"line {line}: {old.__name__} -> {_SWAP_BIN[old].__name__}"
    elif kind == "bool":
        old = type(node.op)  # type: ignore[attr-defined]
        node.op = ast.Or() if old is ast.And else ast.And()  # type: ignore[attr-defined]
        what = f"line {line}: {old.__name__} -> {type(node.op).__name__}"  # type: ignore[attr-defined]
    else:
        old_v = node.value  # type: ignore[attr-defined]
        node.value = old_v + 1  # type: ignore[attr-defined]
        what = f"line {line}: {old_v} -> {old_v + 1}"
    return ast.unparse(tree), what


def plant_and_check(blocks: dict[str, str], checks: Path, scratch: Path, per_helper: int = PER_HELPER) -> dict[str, Any]:
    """Run every helper's checks against its planted bugs. Returns the record (also the JSON that is saved)."""
    out: dict[str, Any] = {"helpers": {}, "planted": 0, "caught": 0}
    for name, code in blocks.items():
        test_file = checks / f"test_{name}.py"
        rows: list[dict[str, Any]] = []
        if not test_file.exists():
            out["helpers"][name] = {"note": "no check file", "mutants": rows}
            continue
        for k in range(per_helper):
            m = mutate(code, k)
            if m is None:
                break
            bad, what = m
            folder = scratch / f"{name}-{k}"
            (folder / "app").mkdir(parents=True, exist_ok=True)
            (folder / "app" / "__init__.py").write_text("", encoding="utf-8")
            write_rules(folder, {**blocks, name: bad})
            passed, _ = run_checks(folder, test_file)
            rows.append({"change": what, "caught": not passed})
            shutil.rmtree(folder, ignore_errors=True)
        caught = sum(r["caught"] for r in rows)
        out["helpers"][name] = {"planted": len(rows), "caught": caught, "mutants": rows}
        out["planted"] += len(rows)
        out["caught"] += caught
    return out


def save(record: dict[str, Any], checks: Path, version: str) -> Path:
    path = checks / "mutants" / f"{version}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return path
