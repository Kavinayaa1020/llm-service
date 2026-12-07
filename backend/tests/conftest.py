import asyncio
import os
import sys

import httpx
import pytest
import pytest_asyncio

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cache import ResponseCache  # noqa: E402
from config import Settings  # noqa: E402
from main import create_app  # noqa: E402
from providers import ProviderError  # noqa: E402
from router import Router  # noqa: E402


class FakeProvider:
    """Duck-typed provider with scriptable behaviour."""

    def __init__(self, name, pieces=("Hello", " world"), fail=None, fail_after=None, models=("m1",),
                 configured=True, delay=0.0, per_model=None):
        self.name, self.pieces, self.fail, self.fail_after = name, list(pieces), fail, fail_after
        self.models, self.configured, self.delay = list(models), configured, delay
        self.per_model = per_model or {}  # model -> ProviderError to raise
        self.calls = 0

    async def stream(self, model, system, messages, max_tokens, temperature=None, json_mode=False):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if model in self.per_model:
            raise self.per_model[model]
        if self.fail and self.fail_after is None:
            raise self.fail
        for i, p in enumerate(self.pieces):
            if self.fail and self.fail_after is not None and i == self.fail_after:
                raise self.fail
            yield p

    async def list_models(self):
        return list(self.models)


def make_settings(**kw) -> Settings:
    base = dict(_env_file=None, cache_db_path=":memory:", first_token_timeout=1.0, read_timeout=1.0, total_timeout=5.0)
    base.update(kw)
    return Settings(**base)


@pytest.fixture
def settings():
    return make_settings()


def build_router(settings, providers, ttl=3600, max_entries=100):
    cache = ResponseCache(":memory:", ttl, max_entries, True)
    return Router(settings, {p.name: p for p in providers}, cache)


@pytest.fixture
def fakes():
    return {
        "gemini": FakeProvider("gemini", pieces=["G1", "G2"]),
        "groq": FakeProvider("groq", pieces=["R1", "R2"]),
        "nvidia": FakeProvider("nvidia", pieces=["N1", "N2"]),
    }


@pytest.fixture
def router(settings, fakes):
    return build_router(settings, list(fakes.values()))


@pytest_asyncio.fixture
async def client(settings, router):
    app = create_app(settings, router)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            yield c


def parse_sse(text: str):
    events = []
    for block in text.strip().split("\n\n"):
        ev, data = None, None
        for line in block.splitlines():
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                import json
                data = json.loads(line[5:].strip())
        if ev:
            events.append((ev, data))
    return events
