import time

import pytest

from providers import ProviderError
from tests.conftest import FakeProvider, build_router, make_settings

KW = dict(kind="chat", system="s", max_tokens=100, temperature=0.5)
MSG = [{"role": "user", "content": "hi"}]


async def collect(router, **extra):
    evs = [e async for e in router.stream(messages=MSG, **{**KW, **extra})]
    return evs


def names(evs):
    return [e["event"] for e in evs]


async def test_gemini_first(router, fakes):
    evs = await collect(router)
    assert "".join(e["text"] for e in evs if e["event"] == "token") == "G1G2"
    done = evs[-1]
    assert done["event"] == "done" and done["provider"] == "gemini" and not done["cached"]
    assert fakes["groq"].calls == 0


async def test_fallback_gemini_to_groq_to_nvidia(settings):
    g = FakeProvider("gemini", fail=ProviderError("server", "boom"))
    r = FakeProvider("groq", fail=ProviderError("rate_limit", "429"))
    n = FakeProvider("nvidia", pieces=["N"])
    router = build_router(settings, [g, r, n])
    evs = await collect(router)
    assert evs[-1]["provider"] == "nvidia"
    assert [e["failed"] for e in evs if e["event"] == "fallback"] == ["gemini", "groq"]
    attempts = evs[-1]["attempts"]
    assert [(a["provider"], a["ok"]) for a in attempts] == [("gemini", False), ("groq", False), ("nvidia", True)]


async def test_unconfigured_provider_skipped(settings):
    g = FakeProvider("gemini", configured=False)
    r = FakeProvider("groq", pieces=["R"])
    router = build_router(settings, [g, r, FakeProvider("nvidia")])
    evs = await collect(router)
    assert evs[-1]["provider"] == "groq" and g.calls == 0


async def test_all_fail_meaningful_error(settings):
    ps = [FakeProvider(n, fail=ProviderError("auth", "bad key")) for n in ("gemini", "groq", "nvidia")]
    evs = await collect(build_router(settings, ps))
    assert evs[-1]["event"] == "error" and evs[-1]["code"] == "all_failed"
    assert "gemini" in evs[-1]["message"] and "nvidia" in evs[-1]["message"]


async def test_no_keys_configured(settings):
    ps = [FakeProvider(n, configured=False) for n in ("gemini", "groq", "nvidia")]
    evs = await collect(build_router(settings, ps))
    assert evs[-1]["event"] == "error" and evs[-1]["code"] == "no_provider"


async def test_no_switch_after_first_token(settings):
    g = FakeProvider("gemini", pieces=["a", "b", "c"], fail=ProviderError("network", "reset"), fail_after=1)
    r = FakeProvider("groq")
    router = build_router(settings, [g, r])
    evs = await collect(router)
    assert names(evs) == ["meta", "token", "error"]
    assert evs[-1]["code"] == "mid_stream" and evs[-1]["partial"] == "a"
    assert r.calls == 0
    # incomplete answers must not be cached
    assert (await router.cache.stats())["entries"] == 0


async def test_first_token_timeout_falls_back(settings):
    g = FakeProvider("gemini", delay=3)  # first_token_timeout=1
    r = FakeProvider("groq", pieces=["ok"])
    evs = await collect(build_router(settings, [g, r]))
    assert evs[-1]["provider"] == "groq"
    assert "timeout" in evs[-1]["attempts"][0]["error"]


async def test_empty_response_falls_back(settings):
    g = FakeProvider("gemini", pieces=[])
    r = FakeProvider("groq", pieces=["ok"])
    evs = await collect(build_router(settings, [g, r]))
    assert evs[-1]["provider"] == "groq"


async def test_model_fallback_within_provider(settings):
    g = FakeProvider("gemini", models=["old", "new"], per_model={"old": ProviderError("model", "retired")}, pieces=["x"])
    evs = await collect(build_router(settings, [g, FakeProvider("groq")]))
    assert evs[-1]["provider"] == "gemini" and evs[-1]["model"] == "new"


async def test_auth_cooldown_skips_provider_next_time(settings):
    g = FakeProvider("gemini", fail=ProviderError("auth", "bad"))
    r = FakeProvider("groq")
    router = build_router(settings, [g, r])
    await collect(router)
    assert g.calls == 1
    await collect(router, use_cache=False)
    assert g.calls == 1  # in cooldown, not retried
    assert router.cooldown_remaining("gemini") > 0


async def test_forced_provider_has_no_fallback(settings):
    g = FakeProvider("gemini", fail=ProviderError("server", "x"))
    r = FakeProvider("groq")
    evs = await collect(build_router(settings, [g, r]), forced="gemini")
    assert evs[-1]["event"] == "error" and r.calls == 0


# ---------------- cache ----------------
async def test_cache_hit_skips_provider(router, fakes):
    first = await collect(router)
    second = await collect(router)
    assert first[-1]["cached"] is False and second[-1]["cached"] is True
    assert second[0]["cached"] is True and second[-1]["provider"] == "gemini"
    assert fakes["gemini"].calls == 1
    assert "".join(e["text"] for e in second if e["event"] == "token") == "G1G2"


async def test_cache_bypass_for_regenerate(router, fakes):
    await collect(router)
    evs = await collect(router, use_cache=False)
    assert evs[-1]["cached"] is False and fakes["gemini"].calls == 2


async def test_cache_key_differs_by_conversation(router, fakes):
    await collect(router)
    other = [{"role": "assistant", "content": "earlier"}, {"role": "user", "content": "hi"}]
    evs = [e async for e in router.stream(messages=other, **KW)]
    assert evs[-1]["cached"] is False and fakes["gemini"].calls == 2


async def test_cache_key_differs_by_params_and_model(settings):
    a = build_router(settings, [FakeProvider("gemini", models=["m1"])])
    k1 = a.cache_key("chat", "s", MSG, 100, 0.5, False, a.chain(None))
    assert k1 != a.cache_key("chat", "s", MSG, 200, 0.5, False, a.chain(None))
    assert k1 != a.cache_key("chat", "s", MSG, 100, 0.9, False, a.chain(None))
    b = build_router(settings, [FakeProvider("gemini", models=["m2"])])
    assert k1 != b.cache_key("chat", "s", MSG, 100, 0.5, False, b.chain(None))


async def test_cache_expiry(settings, monkeypatch):
    p = FakeProvider("gemini")
    router = build_router(settings, [p], ttl=60)
    await collect(router)
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 61)
    evs = await collect(router)
    assert evs[-1]["cached"] is False and p.calls == 2


async def test_cache_max_entries_evicts_oldest(settings):
    p = FakeProvider("gemini")
    router = build_router(settings, [p], max_entries=2)
    for i in range(4):
        _ = [e async for e in router.stream(messages=[{"role": "user", "content": f"q{i}"}], **KW)]
    assert (await router.cache.stats())["entries"] == 2
