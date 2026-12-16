"""Check everything a real run needs, before spending a run: `python -m harness.doctor`.

It reads .env, then checks, printing one line each (never a key's value):
  - the relay (or HTTPS) settings are present;
  - each model role answers a one-word prompt (and, if a model name is wrong, lists the names the
    provider offers that look close);
  - the GitHub App can get a token for the org and knows its bot user.
"""

from __future__ import annotations

import asyncio
import os

import httpx

from . import config

config.load_dotenv()  # before the model roles are read, so VDH_MODEL_* in .env take effect

from . import llm  # noqa: E402
from .github import GitHubApp, GitHubError  # noqa: E402


async def main() -> int:
    bad = 0

    def line(ok: bool, what: str, detail: str = "") -> None:
        nonlocal bad
        bad += 0 if ok else 1
        print(f"{'OK  ' if ok else 'FAIL'} {what}" + (f": {detail}" if detail else ""))

    relay = bool(os.environ.get("SIMHOURS_RELAY_URL") and os.environ.get("SIMHOURS_RELAY_KEY"))
    https = bool(os.environ.get("SIMHOURS_ENDPOINT_SECRET") or os.environ.get("SIMHOURS_SIGNING_SECRET"))
    line(relay or https, "transport settings", "relay" if relay else ("https" if https else "set SIMHOURS_RELAY_KEY/URL"))

    tested: dict[str, str] = {}
    for role, spec in llm.ROLES.items():
        if spec in tested:  # one call per model, to save free-tier quota
            print(f"{tested[spec][:4]} model {role}: same model as above ({spec})")
            continue
        try:
            r = await llm._chat(role, [{"role": "user", "content": "Answer with the single word OK."}],
                                temperature=0, max_tokens=200, json_mode=False, timeout_s=180, max_wait_s=30)
            line(True, f"model {role}", f"{spec} answered in {r.seconds}s")
            tested[spec] = "OK  "
        except Exception as e:  # keep going: report every role
            hint = await _close_names(spec)
            line(False, f"model {role}", f"{spec}: {str(e)[:160]}" + (f" | available: {hint}" if hint else ""))
            tested[spec] = "FAIL"

    gh = GitHubApp.from_env()
    if gh is None:
        line(False, "GitHub App", "set VDH_GITHUB_APP_ID, VDH_GITHUB_APP_KEY, VDH_GITHUB_ORG")
    else:
        try:
            await gh.token()
            who = await gh.identity()
            line(True, "GitHub App", f"installed on {gh.org}; commits as {who.name}")
        except (GitHubError, OSError) as e:
            line(False, "GitHub App", str(e)[:200])
    print("All checks passed." if not bad else f"{bad} check(s) failed.")
    return 1 if bad else 0


async def _close_names(spec: str) -> str:
    provider, _, model = spec.partition(":")
    base, keys = llm.PROVIDERS.get(provider, (None, ()))
    key = next((os.environ[k] for k in keys if os.environ.get(k)), None)
    if not base or not key:
        return ""
    try:
        async with httpx.AsyncClient(timeout=20) as h:
            r = await h.get(base + "/models", headers={"Authorization": f"Bearer {key}"})
        names = [m.get("id", "") for m in r.json().get("data", [])]
    except Exception:
        return ""
    stem = model.split("-")[0]
    close = [n.split("/")[-1] for n in names if stem in n][:12]
    return ", ".join(close)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
