"""Adapter tests against httpx.MockTransport (no network)."""
import json

import httpx
import pytest

from config import Settings
from providers import GeminiProvider, OpenAICompatProvider, ProviderError

S = Settings(_env_file=None, gemini_api_key="gk-SECRET", groq_api_key="rk-SECRET", nvidia_api_key="nk-SECRET")
MSGS = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "yo"}, {"role": "user", "content": "again"}]


def sse(*events):
    return ("".join(f"data: {json.dumps(e) if not isinstance(e, str) else e}\n\n" for e in events)).encode()


def client_for(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def collect(agen):
    return [x async for x in agen]


async def test_gemini_request_shape_and_parsing():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["headers"], seen["body"] = str(req.url), req.headers, json.loads(req.content)
        return httpx.Response(200, content=sse(
            {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}]}}]},
            {"candidates": [{"content": {"parts": [{"text": "Hel"}]}}]},
            {"candidates": [{"content": {"parts": [{"text": "lo"}]}, "finishReason": "STOP"}]}),
            headers={"content-type": "text/event-stream"})

    p = GeminiProvider(S, client_for(handler))
    out = await collect(p.stream("gemini-3.5-flash-lite", "be brief", MSGS, 256, 0.5, json_mode=True))
    assert out == ["Hel", "lo"]
    assert "gemini-3.5-flash-lite:streamGenerateContent?alt=sse" in seen["url"]
    assert "SECRET" not in seen["url"] and seen["headers"]["x-goog-api-key"] == "gk-SECRET"
    b = seen["body"]
    assert [c["role"] for c in b["contents"]] == ["user", "model", "user"]
    assert b["systemInstruction"]["parts"][0]["text"] == "be brief"
    assert b["generationConfig"]["maxOutputTokens"] == 256 and b["generationConfig"]["responseMimeType"] == "application/json"
    assert "temperature" not in b["generationConfig"]  # ignored by Gemini 3.x, so not sent by default


async def test_openai_compat_parsing_ignores_reasoning_and_done():
    seen = {}

    def handler(req):
        seen["url"], seen["body"], seen["auth"] = str(req.url), json.loads(req.content), req.headers["authorization"]
        return httpx.Response(200, content=sse(
            {"choices": [{"delta": {"role": "assistant", "reasoning": "hmm"}}]},
            {"choices": [{"delta": {"content": "Hi"}}]},
            {"choices": [{"delta": {"content": "!"}}]}, "[DONE]"))

    p = OpenAICompatProvider("groq", S, client_for(handler))
    assert await collect(p.stream("openai/gpt-oss-20b", "sys", MSGS, 300, 0.4, json_mode=True)) == ["Hi", "!"]
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions" and seen["auth"] == "Bearer rk-SECRET"
    b = seen["body"]
    assert b["stream"] is True and b["max_completion_tokens"] == 300 and b["reasoning_effort"] == "low"
    assert b["response_format"] == {"type": "json_object"} and b["messages"][0] == {"role": "system", "content": "sys"}


async def test_nvidia_uses_max_tokens_and_own_base_url():
    seen = {}

    def handler(req):
        seen["url"], seen["body"] = str(req.url), json.loads(req.content)
        return httpx.Response(200, content=sse({"choices": [{"delta": {"content": "x"}}]}, "[DONE]"))

    p = OpenAICompatProvider("nvidia", S, client_for(handler))
    await collect(p.stream("nvidia/nemotron-3-nano-30b-a3b", "", MSGS, 128, 0.2, json_mode=True))
    assert seen["url"] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert seen["body"]["max_tokens"] == 128 and "response_format" not in seen["body"]
    assert all(m["role"] != "system" for m in seen["body"]["messages"])


@pytest.mark.parametrize("status,body,kind", [
    (401, "bad key", "auth"), (403, "forbidden", "auth"), (429, "quota", "rate_limit"),
    (404, "model not found", "model"), (400, "The model `x` has been decommissioned", "model"),
    (400, "invalid field", "bad_request"), (500, "oops", "server"), (503, "down", "server")])
async def test_error_classification(status, body, kind):
    p = OpenAICompatProvider("groq", S, client_for(lambda r: httpx.Response(status, text=body, headers={"retry-after": "7"})))
    with pytest.raises(ProviderError) as ei:
        await collect(p.stream("m", "", MSGS, 10))
    assert ei.value.kind == kind
    if kind == "rate_limit":
        assert ei.value.retry_after == 7.0


async def test_timeout_and_network_errors():
    def boom_timeout(req):
        raise httpx.ReadTimeout("slow", request=req)

    def boom_net(req):
        raise httpx.ConnectError("dns", request=req)

    for h, kind in ((boom_timeout, "timeout"), (boom_net, "network")):
        p = GeminiProvider(S, client_for(h))
        with pytest.raises(ProviderError) as ei:
            await collect(p.stream("m", "", MSGS, 10))
        assert ei.value.kind == kind


async def test_inline_error_event_raises():
    p = OpenAICompatProvider("nvidia", S, client_for(lambda r: httpx.Response(200, content=sse({"error": {"message": "overloaded"}}))))
    with pytest.raises(ProviderError):
        await collect(p.stream("m", "", MSGS, 10))


async def test_missing_key_means_not_configured():
    s = Settings(_env_file=None)
    assert not GeminiProvider(s, client_for(lambda r: httpx.Response(200))).configured


def test_model_ids_are_configurable_via_env(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "my/custom-model")
    monkeypatch.setenv("GROQ_MODEL_FALLBACKS", "a/b, c/d")
    s = Settings(_env_file=None)
    assert s.models_for("groq") == ["my/custom-model", "a/b", "c/d"]
