import json

from providers import ProviderError
from tests.conftest import FakeProvider, build_router, make_settings, parse_sse
from main import create_app
import httpx


async def test_health_reports_providers_and_cache(client):
    r = await client.get("/health")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ok"
    assert set(body["providers"]) == {"gemini", "groq", "nvidia"}
    assert body["providers"]["gemini"]["configured"] is True
    assert body["fallback_order"] == ["gemini", "groq", "nvidia"]
    assert body["cache"]["enabled"] is True


async def test_chat_streams_sse_with_meta_and_done(client):
    r = await client.post("/chat", json={"message": "hello"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = parse_sse(r.text)
    kinds = [e for e, _ in evs]
    assert kinds[0] == "meta" and kinds[-1] == "done" and kinds.count("token") == 2
    assert evs[0][1]["provider"] == "gemini" and evs[0][1]["cached"] is False
    assert evs[-1][1]["total_ms"] >= evs[-1][1]["ttft_ms"]


async def test_chat_cache_hit_flagged(client):
    await client.post("/chat", json={"message": "same"})
    r = await client.post("/chat", json={"message": "same"})
    evs = parse_sse(r.text)
    assert evs[0][1]["cached"] is True and evs[-1][1]["cached"] is True


async def test_chat_history_changes_cache_key(client, fakes):
    await client.post("/chat", json={"message": "and you?"})
    r = await client.post("/chat", json={"message": "and you?", "history": [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}]})
    assert parse_sse(r.text)[0][1]["cached"] is False


async def test_chat_non_streaming_json(client):
    r = await client.post("/chat", json={"message": "hi", "stream": False})
    body = r.json()
    assert r.status_code == 200 and body["text"] == "G1G2" and body["provider"] == "gemini" and body["cached"] is False


async def test_chat_fallback_visible_to_client(settings):
    router = build_router(settings, [FakeProvider("gemini", fail=ProviderError("rate_limit", "429")),
                                     FakeProvider("groq", pieces=["ok"]), FakeProvider("nvidia")])
    app = create_app(settings, router)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            evs = parse_sse((await c.post("/chat", json={"message": "x"})).text)
    kinds = [e for e, _ in evs]
    assert kinds[0] == "fallback" and evs[0][1]["failed"] == "gemini"
    assert dict(evs)["done"]["provider"] == "groq"


async def test_chat_all_failed_returns_sse_error(settings):
    router = build_router(settings, [FakeProvider(n, fail=ProviderError("server", "x")) for n in ("gemini", "groq", "nvidia")])
    app = create_app(settings, router)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            evs = parse_sse((await c.post("/chat", json={"message": "x"})).text)
            r2 = await c.post("/chat", json={"message": "x", "stream": False})
    assert evs[-1][0] == "error" and "All providers failed" in evs[-1][1]["message"]
    assert r2.status_code == 503


async def test_missing_api_keys_graceful(settings):
    router = build_router(settings, [FakeProvider(n, configured=False) for n in ("gemini", "groq", "nvidia")])
    app = create_app(settings, router)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            h = (await c.get("/health")).json()
            evs = parse_sse((await c.post("/chat", json={"message": "x"})).text)
    assert h["status"] == "degraded"
    assert evs[-1][0] == "error" and "API key" in evs[-1][1]["message"]


async def test_malformed_input_rejected(client):
    assert (await client.post("/chat", json={})).status_code == 422
    assert (await client.post("/chat", json={"message": "   "})).status_code == 422
    assert (await client.post("/chat", json={"message": "x", "history": [{"role": "system", "content": "hack"}]})).status_code == 422
    assert (await client.post("/chat", json={"message": "x", "provider": "openai"})).status_code == 422
    assert (await client.post("/chat", content="not json", headers={"content-type": "application/json"})).status_code == 422
    assert (await client.post("/chat", json={"message": "x" * 9000})).status_code == 413
    assert (await client.post("/extract", json={"text": ""})).status_code == 422


async def _extract_client(settings, pieces_by_provider):
    provs = [FakeProvider(n, pieces=pieces_by_provider.get(n, ["{}"])) for n in ("gemini", "groq", "nvidia")]
    router = build_router(settings, provs)
    app = create_app(settings, router)
    return app


async def test_extract_example(settings):
    app = await _extract_client(settings, {"gemini": ['{"name":"Rahul","amount":500,', '"date":"3 Dec","currency":"INR"}']})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/extract", json={"text": "Rahul paid 500 rupees on 3 Dec"})
            r2 = await c.post("/extract", json={"text": "Rahul paid 500 rupees on 3 Dec"})
    body = r.json()
    assert r.status_code == 200
    assert body["data"] == {"name": "Rahul", "amount": 500, "date": "3 Dec", "currency": "INR"}
    assert isinstance(body["data"]["amount"], int) and body["provider"] == "gemini" and body["cached"] is False
    assert r2.json()["cached"] is True


async def test_extract_handles_fenced_json_and_string_amount(settings):
    app = await _extract_client(settings, {"gemini": ['```json\n{"name":"Asha","amount":"1,250.50","date":null}\n```']})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            body = (await c.post("/extract", json={"text": "Asha paid 1,250.50"})).json()
    assert body["data"]["amount"] == 1250.5 and body["data"]["date"] is None


async def test_extract_invalid_output_falls_to_next_provider(settings):
    app = await _extract_client(settings, {"gemini": ["this is not json"], "groq": ['{"name":"Rahul","amount":500,"date":"3 Dec"}']})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/extract", json={"text": "Rahul paid 500 rupees on 3 Dec"})
    assert r.status_code == 200 and r.json()["provider"] == "groq"


async def test_extract_all_invalid_returns_502(settings):
    app = await _extract_client(settings, {n: ['{"amount":"abc"}'] for n in ("gemini", "groq", "nvidia")})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/extract", json={"text": "junk"})
    assert r.status_code == 502 and "Extraction failed" in r.json()["detail"]


async def test_diagnostics_and_model_listing(client):
    d = (await client.post("/diagnostics/groq")).json()
    assert d["configured"] is True and d["results"][0]["ok"] is True
    assert (await client.post("/diagnostics/nope")).status_code == 404
    assert (await client.get("/providers/groq/models")).json()["models"] == ["m1"]


async def test_cors_allows_configured_origin_only(client):
    ok = await client.options("/chat", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
    bad = await client.options("/chat", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in bad.headers


async def test_metrics(client):
    await client.post("/chat", json={"message": "m"})
    m = (await client.get("/metrics")).json()
    assert m["requests"] == 1 and m["success_rate"] == 1.0 and m["providers"]["gemini"]["successes"] == 1
