"""The harness's own GitHub identity (brief item 3): a GitHub App installed on the sebrina-factory org.

Plain words: the harness, not Sebrina's personal account, creates one repo per product, opens an issue
per stage, and pushes the commits. Every commit is authored by the App's bot user, so the repo history
shows the harness did the work.

How it gets access, with no personal credential inside the harness:
  1. sign a short JWT with the App's private key (VDH_GITHUB_APP_KEY, a .pem outside the repo)
  2. find the App's installation on the org (VDH_GITHUB_ORG)
  3. exchange the JWT for an installation token (valid 1 hour; refreshed when it is near expiry)
  4. use that token for the REST API and for `git push` over https
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import asyncio

import httpx
import jwt

API = "https://api.github.com"


class GitHubError(Exception):
    pass


@dataclass
class Identity:
    name: str
    email: str


class GitHubApp:
    def __init__(self, app_id: str, key_path: str, org: str, http: httpx.AsyncClient | None = None):
        self.app_id = app_id
        self.key = Path(key_path).read_text(encoding="utf-8")
        self.org = org
        self._http = http or httpx.AsyncClient(timeout=30)
        self._token: str | None = None
        self._token_exp = 0.0
        self._installation: int | None = None
        self._identity: Identity | None = None

    @classmethod
    def from_env(cls) -> "GitHubApp | None":
        app_id, key, org = (os.environ.get("VDH_GITHUB_APP_ID"), os.environ.get("VDH_GITHUB_APP_KEY"),
                            os.environ.get("VDH_GITHUB_ORG"))
        if not (app_id and key and org):
            return None
        return cls(app_id, key, org)

    def app_jwt(self, now: float | None = None) -> str:
        now = int(now or time.time())
        # iat 60 s in the past allows for clock drift (GitHub's advice); at most 10 minutes long.
        return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": str(self.app_id)}, self.key, algorithm="RS256")

    async def _req(self, method: str, path: str, *, token: str | None = None, app: bool = False,
                   json: Any = None, ok: tuple[int, ...] = (200, 201)) -> Any:
        auth = f"Bearer {self.app_jwt()}" if app else f"token {token or await self.token()}"
        # GitHub is slow now and then (a ReadTimeout failed a whole order on 16 Dec): retry, then raise
        # GitHubError, which every caller treats as "carry on without GitHub for this step".
        last: Exception | None = None
        for attempt in range(3):
            try:
                r = await self._http.request(method, API + path, json=json, headers={
                    "Authorization": auth, "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28"})
                break
            except httpx.HTTPError as e:
                last = e
                await asyncio.sleep(2 * (attempt + 1))
        else:
            raise GitHubError(f"{method} {path}: {type(last).__name__} after 3 tries")
        if r.status_code not in ok:
            raise GitHubError(f"{method} {path}: HTTP {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else None

    async def token(self) -> str:
        if self._token and time.time() < self._token_exp - 300:
            return self._token
        if self._installation is None:
            for inst in await self._req("GET", "/app/installations", app=True):
                if inst.get("account", {}).get("login", "").lower() == self.org.lower():
                    self._installation = inst["id"]
            if self._installation is None:
                raise GitHubError(f"the App is not installed on {self.org}")
        res = await self._req("POST", f"/app/installations/{self._installation}/access_tokens", app=True)
        self._token = res["token"]
        self._token_exp = time.time() + 3600
        return self._token

    async def identity(self) -> Identity:
        """The App's bot user, used as the author of every commit."""
        if self._identity is None:
            app = await self._req("GET", "/app", app=True)
            slug = app["slug"]
            user = await self._req("GET", f"/users/{slug}[bot]", app=False)
            self._identity = Identity(name=f"{slug}[bot]", email=f"{user['id']}+{slug}[bot]@users.noreply.github.com")
        return self._identity

    async def ensure_repo(self, name: str, description: str, private: bool = True) -> str:
        """Create the product repo in the org if it does not exist. Returns its html_url."""
        try:
            repo = await self._req("GET", f"/repos/{self.org}/{name}")
            return repo["html_url"]
        except GitHubError as e:
            if "HTTP 404" not in str(e):
                raise
        repo = await self._req("POST", f"/orgs/{self.org}/repos",
                               json={"name": name, "description": description[:350], "private": private,
                                     "has_issues": True, "auto_init": False})
        return repo["html_url"]

    async def open_issue(self, repo: str, title: str, body: str, labels: list[str] | None = None) -> int:
        res = await self._req("POST", f"/repos/{self.org}/{repo}/issues",
                              json={"title": title[:250], "body": body[:60000], "labels": labels or []})
        return int(res["number"])

    async def comment(self, repo: str, number: int, body: str) -> None:
        await self._req("POST", f"/repos/{self.org}/{repo}/issues/{number}/comments", json={"body": body[:60000]})

    async def close_issue(self, repo: str, number: int) -> None:
        await self._req("PATCH", f"/repos/{self.org}/{repo}/issues/{number}", json={"state": "closed"})

    async def push_url(self, repo: str) -> str:
        return f"https://x-access-token:{await self.token()}@github.com/{self.org}/{repo}.git"


# ---------------------------------------------------------------------- local git (no secrets in .git/config)
def git(repo_dir: Path, *args: str, env: dict[str, str] | None = None, check: bool = True) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=repo_dir, capture_output=True, text=True,
                           env={**os.environ, **(env or {})}, timeout=120)
    except subprocess.TimeoutExpired:
        raise GitHubError(f"git {args[0]} timed out") from None
    if check and r.returncode != 0:
        # Never echo the push URL: it carries a token.
        raise GitHubError(f"git {args[0]} failed: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def init_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    if not (repo_dir / ".git").exists():
        git(repo_dir, "init", "-q", "-b", "main")


def commit_all(repo_dir: Path, message: str, who: Identity) -> str | None:
    """Commit everything as the App's bot user. Returns the new commit sha, or None if nothing changed."""
    git(repo_dir, "add", "-A")
    if not git(repo_dir, "status", "--porcelain"):
        return None
    env = {"GIT_AUTHOR_NAME": who.name, "GIT_AUTHOR_EMAIL": who.email,
           "GIT_COMMITTER_NAME": who.name, "GIT_COMMITTER_EMAIL": who.email}
    git(repo_dir, "commit", "-q", "-m", message, env=env)
    return git(repo_dir, "rev-parse", "HEAD")


def push(repo_dir: Path, url: str) -> None:
    """Push main to the url given (with a fresh token), without saving the url in the repo's config."""
    git(repo_dir, "push", "-q", url, "HEAD:refs/heads/main")
