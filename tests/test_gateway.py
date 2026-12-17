"""Final 2: a role set to "simhours:<model>" goes to Sim Hours' model service with its key; nothing else does."""
import asyncio

import httpx
import pytest

from harness import llm


def _patch(monkeypatch, seen):
    real = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}],
                                         "usage": {"prompt_tokens": 3, "completion_tokens": 1}})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def test_simhours_role_uses_the_service_address_and_key(monkeypatch):
    seen = []
    _patch(monkeypatch, seen)
    monkeypatch.delenv("VDH_FAKE_LLM", raising=False)
    monkeypatch.setenv("SIMHOURS_MODEL_OPENAI_BASE_URL", "https://models.sim.example/v1/")
    monkeypatch.setenv("SIMHOURS_MODEL_API_KEY", "k-test")
    r = asyncio.run(llm.chat("simhours:some-model", [{"role": "user", "content": "hi"}]))
    assert r.text == "ok" and r.model == "simhours:some-model" and r.input_tokens == 3
    assert str(seen[0].url) == "https://models.sim.example/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer k-test"


def test_simhours_without_address_fails_clearly(monkeypatch):
    monkeypatch.delenv("VDH_FAKE_LLM", raising=False)
    monkeypatch.delenv("SIMHOURS_MODEL_OPENAI_BASE_URL", raising=False)
    with pytest.raises(llm.LLMError, match="SIMHOURS_MODEL_OPENAI_BASE_URL"):
        asyncio.run(llm._chat("simhours:m", [], temperature=0, max_tokens=1, json_mode=False, timeout_s=1,
                              max_wait_s=1))


def test_other_providers_unchanged(monkeypatch):
    seen = []
    _patch(monkeypatch, seen)
    monkeypatch.delenv("VDH_FAKE_LLM", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    asyncio.run(llm.chat("gemini:x", [{"role": "user", "content": "hi"}]))
    assert str(seen[0].url).startswith("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions")
