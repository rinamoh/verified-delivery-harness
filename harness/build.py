"""The stage loop, the examiner and the gate (brief items 4 and 5; Final 3 "Build and traceability", "Checks and gate").

Plain words:
  1. PLAN    The mold model turns the mold into "contracts": small pure functions the app needs for its
             calculations (days since delivery, which window applies, the most that can be refunded, fees,
             kit part prices...). Each contract has a signature, a doc line, the rule ids it serves and worked
             examples taken from the mold.
  2. EXAMINE The examiner (a different model, from a different provider) writes pytest checks for each
             contract into the CHECKS repo. The builder never sees these checks, only whether they pass.
  3. BUILD   For each contract (one stage, one issue), the builder writes the function. The harness runs the
             examiner's checks. If they fail, the builder gets the failure messages (not the test code) and
             tries again, up to MAX_TRIES. Every try is a ledger line.
  4. GATE    A function is registered in rules.py only if all its checks pass. One that never passes is left
             out and its issue stays open with the reason; the app then does that calculation with the model,
             which is the safety net, and the release notes say so.
The builder is our own small file-writing loop rather than mini-swe-agent or OpenCode: both need a Unix shell
for their tool calls, and the harness runs on Windows. Decision recorded in DESIGN.md.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import llm
from .records import Records

MAX_TRIES = 3
MAX_CONTRACTS = 8
HARNESS_NAME = "vdh-stage-loop"
RULES_HEADER = (Path(__file__).parent / "templates" / "app" / "app" / "rules.py").read_text(encoding="utf-8")


@dataclass
class StageResult:
    name: str
    passed: bool
    tries: int
    code: str
    failures: str
    issue: int | None = None


# ---------------------------------------------------------------------- 1. plan
async def plan_contracts(mold: dict[str, Any]) -> tuple[list[dict[str, Any]], llm.Reply]:
    prompt = (
        "You design small, pure Python functions (no I/O) that a support app needs to apply this client's rules "
        "exactly: date arithmetic, which time window applies, money amounts, caps, fees, deductions, prorating.\n"
        f"Write at most {MAX_CONTRACTS} contracts. Each: name (snake_case), signature (Python, typed, plain "
        "arguments only: str, int, float, bool, list, dict), doc (one line: what it returns), rule_ids, and 3 to 6 "
        "examples with exact expected results taken from the mold's numbers. Money in integer cents.\n"
        'Answer only JSON: {"contracts": [{"name": "...", "signature": "def f(a: int) -> int", "doc": "...", '
        '"rule_ids": ["R1"], "examples": [{"args": {"a": 1}, "expected": 2}]}]}\n\n'
        f"MOLD: {json.dumps(mold, ensure_ascii=False)[:20000]}"
    )
    reply = await llm.chat("mold", [{"role": "user", "content": prompt}], json_mode=True, max_tokens=8192)
    data = llm.parse_json(reply.text)
    contracts = [c for c in (data.get("contracts") if isinstance(data, dict) else []) or []
                 if isinstance(c, dict) and re.fullmatch(r"[a-z_][a-z0-9_]*", str(c.get("name", "")))]
    return contracts[:MAX_CONTRACTS], reply


# ---------------------------------------------------------------------- 2. examine
async def write_checks(contract: dict[str, Any], mold: dict[str, Any]) -> tuple[str, llm.Reply | None]:
    """The examiner's pytest file for one contract. Its own examples always go in, model or not."""
    name = contract["name"]
    base = [f"from app.rules import HELPERS", "", "",
            f"def _f():", f"    assert {name!r} in HELPERS, 'helper {name} is not registered'",
            f"    return HELPERS[{name!r}]['fn']", ""]
    allowed = _param_names(str(contract.get("signature", "")))
    examples = [ex for ex in contract.get("examples") or []
                if isinstance(ex, dict) and isinstance(ex.get("args"), dict)
                and (not allowed or set(ex["args"]) <= allowed)]
    for i, ex in enumerate(examples):
        base += ["", f"def test_{name}_example_{i}():",
                 f"    assert _f()(**{ex.get('args')!r}) == {ex.get('expected')!r}"]
    reply = None
    try:
        prompt = (
            "You are the examiner. Write extra pytest checks for this function, from the client's rules below: "
            "edge cases at every boundary (the day before, on, and after a limit; zero; exact limit), and "
            "anything the rules say about exceptions. Call it as _f()(name=value, ...) using ONLY the parameter "
            f"names in this signature: {contract.get('signature')}. Test functions take NO parameters (no "
            "fixtures). Do not import anything. Answer only the Python test functions (def test_...), no prose.\n"
            f"CONTRACT: {json.dumps(contract)}\nMOLD RULES: {json.dumps(mold.get('rules'), ensure_ascii=False)[:6000]}"
        )
        reply = await llm.chat("examiner", [{"role": "user", "content": prompt}], max_tokens=2048)
        extra = sanitize_checks(_code_only(reply.text), contract)
        if extra:
            base += ["", "", "# --- examiner's edge cases ---", extra]
    except (llm.LLMError, SyntaxError):
        pass
    return "\n".join(base) + "\n", reply


def sanitize_checks(code: str, contract: dict[str, Any]) -> str:
    """Keep only well-formed examiner tests: a broken test would fail every builder for the examiner's
    mistake. Drops tests that take parameters (fixtures) or call the helper with names not in its signature."""
    import ast
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return ""
    allowed = _param_names(str(contract.get("signature", "")))
    keep = []
    for node in tree.body:
        if not (isinstance(node, ast.FunctionDef) and node.name.startswith("test_")):
            continue
        if node.args.args or node.args.kwonlyargs or node.args.vararg or node.args.kwarg:
            continue
        bad = False
        for call in (n for n in ast.walk(node) if isinstance(n, ast.Call)):
            if isinstance(call.func, ast.Call) and getattr(call.func.func, "id", "") == "_f":
                if call.args or any(k.arg is None or (allowed and k.arg not in allowed) for k in call.keywords):
                    bad = True
        if not bad:
            keep.append(ast.get_source_segment(code, node) or "")
    return "\n\n\n".join(k for k in keep if k)


def _param_names(signature: str) -> set[str]:
    import ast
    try:
        fn = ast.parse(signature.strip().rstrip(":") + ":\n    pass").body[0]
    except SyntaxError:
        return set()
    if not isinstance(fn, ast.FunctionDef):
        return set()
    return {a.arg for a in fn.args.args + fn.args.kwonlyargs}


# ---------------------------------------------------------------------- 3. build + 4. gate
async def build_stage(contract: dict[str, Any], mold: dict[str, Any], repo: Path, checks: Path,
                      passed_blocks: dict[str, str]) -> tuple[StageResult, list[llm.Reply]]:
    """Build one helper in its own scratch folder (so stages can run side by side), checked alone."""
    name = contract["name"]
    scratch = repo.parent / "stages" / name
    (scratch / "app").mkdir(parents=True, exist_ok=True)
    (scratch / "app" / "__init__.py").write_text("", encoding="utf-8")
    replies: list[llm.Reply] = []
    feedback = ""
    code = ""
    out = ""
    for attempt in range(1, MAX_TRIES + 1):
        prompt = (
            "Write ONE pure Python function for a support app, exactly to this contract. Use only the standard "
            "library (datetime is fine). Decorate it with @helper(\"<the doc line>\"). No other code.\n"
            f"CONTRACT: {json.dumps({k: contract.get(k) for k in ('name', 'signature', 'doc', 'rule_ids', 'examples')})}\n"
            f"THE RULES IT SERVES: {json.dumps([r for r in mold.get('rules') or [] if r.get('id') in (contract.get('rule_ids') or [])], ensure_ascii=False)[:5000]}\n"
            + (f"\nYOUR LAST VERSION FAILED THESE CHECKS (fix the function):\n{feedback}\n" if feedback else "")
            + "Answer only the Python code."
        )
        role = "builder" if attempt < MAX_TRIES else "builder_fallback"
        try:
            reply = await llm.chat(role, [{"role": "user", "content": prompt}], max_tokens=2048)
        except llm.LLMError as e:
            feedback = f"(model error: {e})"
            continue
        replies.append(reply)
        code = _code_only(reply.text)
        write_rules(scratch, {name: code})
        ok, out = await asyncio.to_thread(run_checks, scratch, checks / f"test_{name}.py")
        if ok:
            return StageResult(name, True, attempt, code, ""), replies
        feedback = out[-2500:]
    return StageResult(name, False, MAX_TRIES, code, out[-2500:]), replies


def write_rules(repo: Path, blocks: dict[str, str]) -> None:
    body = RULES_HEADER.rstrip() + "\n\nimport datetime  # noqa: E402,F401\nimport math  # noqa: E402,F401\n"
    for name, code in blocks.items():
        body += f"\n\n# --- stage: {name} ---\n{code.strip()}\n"
    (repo / "app" / "rules.py").write_text(body, encoding="utf-8")


def run_checks(repo: Path, test_file: Path, timeout_s: int = 60) -> tuple[bool, str]:
    env = {**os.environ, "PYTHONPATH": str(repo)}
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider",
                            str(test_file)], cwd=str(repo), env=env, capture_output=True, text=True,
                           timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return False, "checks timed out (an endless loop?)"
    out = r.stdout + r.stderr
    # The builder sees which check failed and why, not the test source.
    lines = [l for l in out.splitlines() if l.startswith(("FAILED", "E ", "ERROR")) or "assert" in l]
    return r.returncode == 0, "\n".join(lines) or out[-1500:]


def _code_only(text: str) -> str:
    m = re.search(r"```(?:python)?\s*(.*?)```", text, re.S)
    code = (m.group(1) if m else text).strip()
    return textwrap.dedent(code)


def ledger(records: Records, *, product_id: str, order_id: str, run_id: str | None, stage: str, role: str,
           replies: list[llm.Reply], started: float, outcome: str, commit: str | None, issue: int | None,
           note: str = "") -> None:
    records.stage_run(product_id=product_id, order_id=order_id, run_id=run_id, stage=stage, harness=HARNESS_NAME,
                      model=",".join(sorted({r.model for r in replies})) or llm.ROLES.get(role, role),
                      input_tokens=sum(r.input_tokens for r in replies),
                      output_tokens=sum(r.output_tokens for r in replies), cost_usd=0.0,
                      started_at=started, ended_at=time.time(), outcome=outcome, commit_sha=commit,
                      issue=str(issue) if issue else None, note=note)
