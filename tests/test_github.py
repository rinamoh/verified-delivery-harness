"""The harness's GitHub App identity, against a fake GitHub API (no network, no real key)."""
from __future__ import annotations

import asyncio
import json

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from harness.github import GitHubApp


def test_app_jwt_installation_token_repo_and_issue(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    (tmp_path / "app.pem").write_bytes(pem)
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path, req.headers["Authorization"].split()[0]))
        p = req.url.path
        if p == "/app/installations":
            claims = jwt.decode(req.headers["Authorization"].split()[1], key.public_key(), algorithms=["RS256"])
            assert claims["iss"] == "12345"
            return httpx.Response(200, json=[{"id": 7, "account": {"login": "sebrina-factory"}}])
        if p == "/app/installations/7/access_tokens":
            return httpx.Response(201, json={"token": "ghs_test"})
        if p == "/repos/sebrina-factory/halden-x":
            return httpx.Response(404, json={})
        if p == "/orgs/sebrina-factory/repos":
            assert json.loads(req.content)["private"] is True
            return httpx.Response(201, json={"html_url": "https://github.com/sebrina-factory/halden-x"})
        if p == "/repos/sebrina-factory/halden-x/issues":
            return httpx.Response(201, json={"number": 1})
        return httpx.Response(500)

    async def go():
        gh = GitHubApp("12345", str(tmp_path / "app.pem"), "sebrina-factory",
                       http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
        url = await gh.ensure_repo("halden-x", "test")
        n = await gh.open_issue("halden-x", "stage 1", "body")
        push = await gh.push_url("halden-x")
        return url, n, push

    url, n, push = asyncio.run(go())
    assert url.endswith("/halden-x") and n == 1
    assert push.startswith("https://x-access-token:ghs_test@github.com/")
    # App-level calls use the JWT (Bearer); repo calls use the installation token.
    assert ("GET", "/app/installations", "Bearer") in calls
    assert ("POST", "/orgs/sebrina-factory/repos", "token") in calls
