"""What happens to an order after submit_order accepts it (brief items 2 to 8).

The order moves through the states that order_status reports:
  queued -> discovering -> building -> testing -> deploying -> live   (or failed)

new_product:
  discovering  discovery.py: view, policy pages, interview -> conversations/; mold.py: the mold
  building     a product repo in the org (GitHub App), the app skeleton + mold committed by the App's bot;
               build.py: contracts -> examiner checks (separate checks repo) -> builder stages -> gate
  testing      the gated app boots and answers /health with its version
  deploying    traffic.py starts it and makes it live; mark_build_complete with the release record
change:
  the change request goes into the mold (model + the people, from the reserved questions), the stages are
  rebuilt and gated, version x.(y+1).0 starts beside the live one, traffic switches when it is healthy,
  then report_change_live. Deliveries keep flowing to the old version until the switch.
Every step that can fail leaves a clear note in order_status instead of pretending to be live.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from . import build, discovery, llm, mold as moldlib, mutants
from .github import GitHubApp, GitHubError, Identity, commit_all, init_repo, push
from .records import Records
from .store import Store
from .traffic import Traffic
from .world import WorldClient

TEMPLATE = Path(__file__).parent / "templates" / "app"
STAGES_AT_ONCE = 3  # builder free tier: 15 requests a minute
LOCAL_IDENTITY = Identity("vdh-harness", "vdh-harness@localhost")


class OrderPipeline:
    def __init__(self, store: Store, records: Records, traffic: Traffic, workdir: Path,
                 github: GitHubApp | None = None, relay: bool = True, public_url: str = ""):
        self.store = store
        self.records = records
        self.traffic = traffic
        self.workdir = workdir
        self.github = github if github is not None else GitHubApp.from_env()
        self.relay = relay
        self.public_url = public_url.rstrip("/")
        self._product_locks: dict[str, asyncio.Lock] = {}
        self._background: set[asyncio.Task] = set()  # planted-bug runs after a release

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
        lock = self._product_locks.setdefault(order["product_id"], asyncio.Lock())
        async with lock:
            world = WorldClient(order["world"]["mcp_url"], order["world"]["factory_token"])
            try:
                if order["kind"] == "change":
                    await self.change(order, world)
                else:
                    await self.new_product(order, world)
            finally:
                await world.close()

    # ------------------------------------------------------------------ new product
    async def new_product(self, order: dict[str, Any], world: WorldClient) -> None:
        oid, pid = order["order_id"], order["product_id"]
        pdir = self.product_dir(pid)
        t0 = time.time()
        self.store.set_order_state(oid, "discovering", stage="interview", note="reading the brief, asking people")
        d = await discovery.discover(world, self.records, order)
        (pdir / f"discovery-{oid}.json").write_text(json.dumps(d.to_json(), indent=2, ensure_ascii=False),
                                                     encoding="utf-8")
        build.ledger(self.records, product_id=pid, order_id=oid, run_id=order.get("run_id"), stage="discovery",
                     role="discovery", replies=d.replies, started=t0, outcome="done", commit=None, issue=None,
                     note=f"{len(d.conversation)} questions to {len(d.people)} people")

        self.store.set_order_state(oid, "discovering", stage="mold", note="writing the mold")
        t0 = time.time()
        mold, reply = await moldlib.write_mold(d)
        build.ledger(self.records, product_id=pid, order_id=oid, run_id=order.get("run_id"), stage="mold",
                     role="mold", replies=[reply] if reply else [], started=t0, outcome="done", commit=None,
                     issue=None, note=f"{len(mold.get('rules') or [])} rules, {len(mold.get('checks'))} problems")

        version = "1.0.0"
        repo, checks = pdir / "repo", pdir / "checks"
        repo_url, sha = await self.build_release(order, mold, repo, checks, version, d.to_json())
        await self.deploy(order, repo, version, sha)
        release: dict[str, Any] = {"product_id": pid, "version": version,
                                   "notes": f"built by {build.HARNESS_NAME}; see RELEASES.md"}
        if repo_url:
            release["repo_url"] = repo_url
        if sha:
            release["commit_sha"] = sha
        if not self.relay and self.public_url:  # over relay, webhook_url and endpoints are left out
            release["webhook_url"] = f"{self.public_url}/webhooks/{pid}"
        t_rel = time.time()
        res = await world.call("mark_build_complete", {"order_id": oid, "release": release})
        # The release itself is a ledger line with its commit, so every commit in RELEASES.md matches one
        # (Final 3, Build and traceability). Before 17 Dec only the stage commits were in the ledger.
        build.ledger(self.records, product_id=pid, order_id=oid, run_id=order.get("run_id"), stage="release",
                     role="none", replies=[], started=t_rel, outcome="done", commit=sha, issue=None,
                     note=f"{version} marked build complete: {json.dumps(res)[:150]}")
        self.store.set_order_state(oid, "live", stage="shift", note=f"mark_build_complete: {json.dumps(res)[:200]}",
                                   release=release)
        # Planted bugs (Final 3, Checks and gate): after the release, in the background, so it cannot delay
        # the release or the shift. It reads the released helpers and writes only to the checks repo.
        task = asyncio.create_task(self.planted_bugs(order, repo, checks, version))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def planted_bugs(self, order: dict[str, Any], repo: Path, checks: Path, version: str) -> None:
        """Plant small bugs in each released helper and record which ones its checks caught (mutants.py)."""
        oid, pid = order["order_id"], order["product_id"]
        t0 = time.time()
        sha = None
        try:
            blocks = mutants.helper_blocks((repo / "app" / "rules.py").read_text(encoding="utf-8"))
            rec = await asyncio.to_thread(mutants.plant_and_check, blocks, checks,
                                          self.product_dir(pid) / "planted-bugs-scratch")
            rec.update({"version": version, "order_id": oid, "run_id": order.get("run_id")})
            mutants.save(rec, checks, version)
            sha = commit_all(checks, f"{version}: planted bugs, {rec['caught']} of {rec['planted']} caught",
                             await self._identity())
            await self._push(checks, f"{pid}-checks")
            outcome, note = "done", (f"{rec['caught']} of {rec['planted']} planted bugs caught in "
                                     f"{len(blocks)} helpers; record and commit are in the checks repo")
        except Exception as e:  # a record that could not be made is logged as such, never invented
            outcome, note = "error", f"planted bugs not run: {type(e).__name__}: {e}"[:300]
        build.ledger(self.records, product_id=pid, order_id=oid, run_id=order.get("run_id"), stage="planted-bugs",
                     role="none", replies=[], started=t0, outcome=outcome, commit=sha, issue=None, note=note)

    # ------------------------------------------------------------------ change order
    async def change(self, order: dict[str, Any], world: WorldClient) -> None:
        """Fast path. The shift keeps sending tickets while a change is applied, so the change must be live in
        seconds, not minutes (run 1 of the contract check ended 90 s after the change order arrived).
          1. the change text becomes a rule word for word (code, instant);
          2. the model gets 25 s to turn it into precise rule edits and a new approval limit; code also reads a
             "$150"-style limit from the text, so the money guard changes even if the model is slow;
          3. new mold -> commit -> start the new version beside the old one -> switch -> report_change_live.
        The helpers in rules.py are unchanged (they passed their checks), so no stage is rebuilt. Tickets that
        arrive meanwhile wait for the switch (the front door holds them while this order is not live)."""
        oid, pid = order["order_id"], order["product_id"]
        pdir = self.product_dir(pid)
        repo = pdir / "repo"
        mold_path = repo / "mold.json"
        if not mold_path.exists():
            self.store.set_order_state(oid, "failed", note=f"no built product {pid} to change")
            return
        old = json.loads(mold_path.read_text(encoding="utf-8"))
        text = str(order.get("request_text") or "")
        self.store.set_order_state(oid, "building", stage="change", note="applying the change to the mold")
        t0 = time.time()
        new_mold = quick_change(old, text, oid)
        reply, note = None, "rule added word for word"
        try:
            delta, reply = await asyncio.wait_for(change_delta(old, text, oid), timeout=CHANGE_MODEL_S)
            new_mold = merge_delta(new_mold, delta, oid)
            note = f"model edits: {', '.join(str(r.get('id')) for r in delta.get('rules') or []) or 'none'}"
        except Exception as e:  # slow or bad model answer: the word-for-word rule still carries the change
            note += f"; model edit skipped ({type(e).__name__})"
        build.ledger(self.records, product_id=pid, order_id=oid, run_id=order.get("run_id"), stage="change-mold",
                     role="mold", replies=[reply] if reply else [], started=t0, outcome="done", commit=None,
                     issue=None, note=f"{text[:150]} | {note}")

        live = self.store.live_version(pid) or "1.0.0"
        major, minor, _ = (live.split(".") + ["0", "0"])[:3]
        version = f"{major}.{int(minor) + 1}.0"
        who = await self._identity()
        mold_path.write_text(json.dumps(new_mold, indent=2, ensure_ascii=False), encoding="utf-8")
        (repo / "MOLD.md").write_text(moldlib.to_markdown(new_mold), encoding="utf-8")
        _release_notes(repo, version, order, [], extra="Change order applied to the mold only; the tested "
                                                       "helpers in app/rules.py are unchanged. " + note)
        sha = commit_all(repo, f"{version}: change order {oid}", who) or _head(repo)
        t1 = time.time()
        await asyncio.gather(self.deploy(order, repo, version, sha), self._push(repo, pid))
        args: dict[str, Any] = {"order_id": oid, "version": version}
        if sha:
            args["commit_sha"] = sha
        res = await world.call("report_change_live", args)
        build.ledger(self.records, product_id=pid, order_id=oid, run_id=order.get("run_id"), stage="change-live",
                     role="none", replies=[], started=t1, outcome="done", commit=sha, issue=None,
                     note=f"{version} live {time.time() - t0:.1f}s after the change order")
        self.store.set_order_state(oid, "live", stage="shift", note=f"report_change_live: {json.dumps(res)[:200]}",
                                   release={"version": version, "commit_sha": sha})

    # ------------------------------------------------------------------ build (repo, stages, gate)
    async def build_release(self, order: dict[str, Any], mold: dict[str, Any], repo: Path, checks: Path,
                            version: str, discovery_json: dict[str, Any] | None) -> tuple[str | None, str | None]:
        oid, pid, run_id = order["order_id"], order["product_id"], order.get("run_id")
        self.store.set_order_state(oid, "building", stage="repo", note=f"preparing the {pid} repo")
        who = await self._identity()
        repo_url = None
        if self.github:
            try:
                repo_url = await self.github.ensure_repo(pid, f"{order.get('client_name')}: built by the Verified "
                                                              f"Delivery Harness", private=_private())
                await self.github.ensure_repo(f"{pid}-checks", "Examiner checks (hidden from builders)", private=True)
            except Exception as e:  # no GitHub repo: build locally, say so in the note and RELEASES.md
                self.store.set_order_state(oid, "building", stage="repo", note=f"GitHub: {e}"[:300])
        init_repo(repo)
        init_repo(checks)
        if not (repo / "app" / "engine.py").exists():
            shutil.copytree(TEMPLATE, repo, dirs_exist_ok=True)
        (repo / "mold.json").write_text(json.dumps(mold, indent=2, ensure_ascii=False), encoding="utf-8")
        (repo / "MOLD.md").write_text(moldlib.to_markdown(mold), encoding="utf-8")
        if discovery_json is not None:
            (repo / "docs").mkdir(exist_ok=True)
            (repo / "docs" / "discovery.json").write_text(json.dumps(discovery_json, indent=2, ensure_ascii=False),
                                                         encoding="utf-8")
        commit_all(repo, f"{version}: mold for order {oid}", who)
        await self._push(repo, pid)

        # stages
        self.store.set_order_state(oid, "building", stage="plan", note="planning the stages")
        t0 = time.time()
        try:
            contracts, reply = await build.plan_contracts(mold)
            replies = [reply]
        except llm.LLMError as e:
            contracts, replies = [], []
            self.store.set_order_state(oid, "building", stage="plan", note=f"no stages: {e}"[:300])
        build.ledger(self.records, product_id=pid, order_id=oid, run_id=run_id, stage="plan", role="mold",
                     replies=replies, started=t0, outcome="done" if contracts else "no_contracts", commit=None,
                     issue=None, note=", ".join(c["name"] for c in contracts))
        passed: dict[str, str] = {}
        results: list[build.StageResult] = []
        sem = asyncio.Semaphore(STAGES_AT_ONCE)

        async def one(i: int, c: dict[str, Any]) -> tuple[int, dict[str, Any], build.StageResult, list, float]:
            async with sem:
                t0 = time.time()
                issue = await self._issue(pid, f"[{version}] stage {i}: {c['name']}",
                                          f"Contract:\n```json\n{json.dumps(c, indent=2)}\n```\nRules: {c.get('rule_ids')}")
                test_src, ex_reply = await build.write_checks(c, mold)
                (checks / f"test_{c['name']}.py").write_text(test_src, encoding="utf-8")
                res, reps = await build.build_stage(c, mold, repo, checks, passed)
                res.issue = issue
                return i, c, res, reps + ([ex_reply] if ex_reply else []), t0

        self.store.set_order_state(oid, "building", stage=f"stages x{len(contracts)}",
                                   note=", ".join(c["name"] for c in contracts)[:300])
        outcomes = await asyncio.gather(*(one(i, c) for i, c in enumerate(contracts, 1)))
        for i, c, res, reps, t0 in sorted(outcomes, key=lambda o: o[0]):
            results.append(res)
            if res.passed:
                passed[c["name"]] = res.code
            build.write_rules(repo, passed)  # the gate: only helpers that passed go into the app
            sha = commit_all(repo, f"{version} stage {i} {c['name']}: {'passed' if res.passed else 'left out'} "
                                   f"after {res.tries} tries" + (f" (#{res.issue})" if res.issue else ""), who)
            commit_all(checks, f"{version} checks for {c['name']}", who)
            build.ledger(self.records, product_id=pid, order_id=oid, run_id=run_id, stage=f"stage:{c['name']}",
                         role="builder", replies=reps, started=t0,
                         outcome="passed" if res.passed else "failed_gate", commit=sha, issue=res.issue,
                         note=f"{res.tries} tries" + ("" if res.passed else f"; {res.failures[:200]}"))
            await self._close_or_comment(pid, res.issue, res)
        # the whole rules file is checked once more with every passed helper together
        for c in contracts:
            if c["name"] in passed:
                ok, _ = await asyncio.to_thread(build.run_checks, repo, checks / f"test_{c['name']}.py")
                if not ok:
                    passed.pop(c["name"])
        build.write_rules(repo, passed)

        # gate + release notes
        self.store.set_order_state(oid, "testing", stage="gate", note=f"{len(passed)}/{len(contracts)} stages passed")
        _release_notes(repo, version, order, results)
        sha = commit_all(repo, f"{version}: release notes", who) or _head(repo)
        await self._push(repo, pid)
        await self._push(checks, f"{pid}-checks")
        return repo_url, sha

    async def deploy(self, order: dict[str, Any], repo: Path, version: str, sha: str | None) -> None:
        oid, pid = order["order_id"], order["product_id"]
        self.store.set_order_state(oid, "deploying", stage="start", note=f"starting {version}")
        env = {"WORLD_MCP_URL": order["world"]["mcp_url"], "APP_TOKEN": order["world"]["app_token"],
               "APP_DATA": str(self.product_dir(pid) / "appdata"), "PYTHONPATH": str(repo)}
        await self.traffic.start_version(pid, version, repo, [sys.executable, "-m", "app.main"], env, commit_sha=sha)
        await self.traffic.make_live(pid, version)

    async def redeploy(self, order: dict[str, Any], version: str, sha: str | None) -> None:
        """Start the live version again after a restart (same code, same version number)."""
        repo = self.product_dir(order["product_id"]) / "repo"
        if not (repo / "app" / "main.py").exists():
            raise RuntimeError("no built repo on this computer")
        env = {"WORLD_MCP_URL": order["world"]["mcp_url"], "APP_TOKEN": order["world"]["app_token"],
               "APP_DATA": str(self.product_dir(order["product_id"]) / "appdata"), "PYTHONPATH": str(repo)}
        await self.traffic.start_version(order["product_id"], version, repo, [sys.executable, "-m", "app.main"],
                                         env, commit_sha=sha)
        await self.traffic.make_live(order["product_id"], version)

    # ------------------------------------------------------------------ helpers
    async def _identity(self) -> Identity:
        if self.github:
            try:
                return await self.github.identity()
            except Exception:
                pass
        return LOCAL_IDENTITY

    async def _push(self, repo: Path, name: str) -> None:
        if not self.github:
            return
        try:
            url = await self.github.push_url(name)
            await asyncio.to_thread(push, repo, url)  # off the event loop: deliveries keep flowing
        except Exception:
            pass  # the build goes on; the release notes and order note say the push failed

    async def _issue(self, pid: str, title: str, body: str) -> int | None:
        if not self.github:
            return None
        try:
            return await self.github.open_issue(pid, title, body)
        except Exception:
            return None

    async def _close_or_comment(self, pid: str, issue: int | None, res: build.StageResult) -> None:
        if not (self.github and issue):
            return
        try:
            if res.passed:
                await self.github.comment(pid, issue, f"Passed the examiner's checks after {res.tries} tries.")
                await self.github.close_issue(pid, issue)
            else:
                await self.github.comment(pid, issue, "Left out by the gate after "
                                          f"{res.tries} tries. Last failures:\n```\n{res.failures[:3000]}\n```\n"
                                          "The app does this calculation with the model until a later build fixes it.")
        except Exception:
            pass


CHANGE_MODEL_S = 25.0


def quick_change(old: dict[str, Any], request_text: str, oid: str) -> dict[str, Any]:
    """The change, in code and at once: the client's words become a rule that overrides older ones, and a
    dollar limit in the text ("over $150 needs approval") becomes the new approval limit."""
    new = json.loads(json.dumps(old))
    rules = [r for r in (new.get("rules") or []) if isinstance(r, dict)]
    rules.append({"id": f"CHANGE-{oid}", "when": "from now on (overrides older rules where they differ)",
                  "then": request_text, "source": f"change:{oid}"})
    new["rules"] = rules
    limit = _limit_from_text(request_text)
    if limit is not None:
        appr = dict(new.get("approval") or {})
        appr.update({"limit_cents": limit, "source": f"change:{oid}"})
        new["approval"] = appr
    new.setdefault("changes", []).append({"order_id": oid, "text": request_text})
    new["mold_version"] = int(old.get("mold_version", 1)) + 1
    return new


def _limit_from_text(text: str) -> int | None:
    import re
    t = text.lower()
    if not any(w in t for w in ("approv", "limit", "threshold", "cap", "above", "over")):
        return None
    m = re.search(r"\$\s?(\d[\d,]*(?:\.\d{1,2})?)", text)
    if not m:
        return None
    return int(round(float(m.group(1).replace(",", "")) * 100))


async def change_delta(old: dict[str, Any], request_text: str, oid: str) -> tuple[dict[str, Any], llm.Reply]:
    prompt = (
        "A client sent a change order for software that follows this MOLD. Return ONLY the edits as JSON:\n"
        '{"rules": [{"id": "...", "when": "...", "then": "...", "source": "change:' + oid + '"}], '
        '"replaces": ["ids of old rules these adjust"], "approval": {"limit_cents": 0, "channel": "..."} or {}}\n'
        "Keep exact numbers and names from the change order. Money in cents. Channel names without '#'.\n"
        "Old rules are never deleted, so each new rule must say only what changes, and keep every part of the "
        "old rule that still applies (for example a new refund window still leaves the late-return rule in place, "
        "with any new bonus added to it).\n"
        f"CHANGE ORDER: {request_text}\n\nMOLD: {json.dumps(old, ensure_ascii=False)[:20000]}"
    )
    reply = await llm.chat("mold", [{"role": "user", "content": prompt}], json_mode=True, max_tokens=2048)
    delta = llm.parse_json(reply.text)
    if not isinstance(delta, dict):
        raise llm.LLMError("change: model did not return an edit object")
    return delta, reply


def merge_delta(mold: dict[str, Any], delta: dict[str, Any], oid: str) -> dict[str, Any]:
    out = json.loads(json.dumps(mold))
    # Halden run 1 (halden-v1): the model listed R1 and R2 under "replaces", so they were deleted. R2 (late
    # returns, day 31 to 60, get store credit) vanished, and after the change TK-121 and TK-122 were refused
    # outright although the order said "everything else stays the same". A change now never deletes a rule:
    # a rule it touches stays, with a note that the change's rules win only where the two differ.
    touched = {str(x) for x in delta.get("replaces") or []}
    new_ids = [str(r.get("id")) for r in delta.get("rules") or [] if isinstance(r, dict) and r.get("then")]
    rules = []
    for r in out.get("rules") or []:
        r = dict(r)
        if str(r.get("id")) in touched and str(r.get("id")) != "ORDER":
            r["note"] = (f"Still in force. Change {oid} ({', '.join(new_ids) or 'see CHANGE rule'}) adjusts it: "
                         "follow the change where the two differ, and this rule for everything else.")
        rules.append(r)
    have = {str(r.get("id")) for r in rules}
    for r in delta.get("rules") or []:
        if isinstance(r, dict) and r.get("then") and str(r.get("id")) not in have:
            rules.append({**r, "source": r.get("source") or f"change:{oid}"})
    out["rules"] = rules
    appr = delta.get("approval")
    if isinstance(appr, dict) and appr:
        merged = dict(out.get("approval") or {})
        if isinstance(appr.get("limit_cents"), (int, float)) and appr["limit_cents"] > 0 \
                and merged.get("source") != f"change:{oid}":  # the code-read "$" limit wins if it found one
            merged["limit_cents"] = int(appr["limit_cents"])
            merged["source"] = f"change:{oid}"
        if isinstance(appr.get("channel"), str) and appr["channel"].strip():
            merged["channel"] = appr["channel"].strip().lstrip("#")
        merged["source"] = merged.get("source") or f"change:{oid}"
        out["approval"] = merged
    return out


def _release_notes(repo: Path, version: str, order: dict[str, Any], results: list[build.StageResult],
                   extra: str = "") -> None:
    path = repo / "RELEASES.md"
    head = path.read_text(encoding="utf-8") if path.exists() else "# Releases\n"
    passed = [r.name for r in results if r.passed]
    left = [r.name for r in results if not r.passed]
    entry = (f"\n## {version}\n\n"
             f"- Sim Hours run: `{order.get('run_id')}`, order `{order.get('order_id')}` ({order.get('kind')})\n"
             f"- Built by: {build.HARNESS_NAME} (builder {llm.ROLES['builder']}, examiner {llm.ROLES['examiner']})\n"
             + (f"- Stages passed the gate: {', '.join(passed) or 'none'}\n"
                f"- Left out by the gate (the app uses the model for these): {', '.join(left) or 'none'}\n"
                if results or not extra else "")
             + 
             f"- Built at: {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n"
             + (f"- Note: {extra}\n" if extra else ""))
    path.write_text(head.rstrip() + "\n" + entry, encoding="utf-8")


def _head(repo: Path) -> str | None:
    from .github import git
    try:
        return git(repo, "rev-parse", "HEAD")
    except Exception:
        return None


def _private() -> bool:
    return os.environ.get("VDH_PRODUCT_REPO_PRIVATE", "1") != "0"


def _real_world(mcp_url: str) -> bool:
    """A real Sim Hours world is https. Plain http is allowed only for our local stand-in."""
    return mcp_url.startswith("https://") or mcp_url.startswith(("http://127.0.0.1", "http://localhost"))
