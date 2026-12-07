"""Fallback router: Gemini -> Groq -> NVIDIA (order configurable).

Rules
* A provider is only abandoned *before* its first token is produced.
* Once a token has been streamed the answer is committed to that provider. A later failure
  is reported as an error event; we never splice a second provider onto a half-written answer.
* Only complete, successful answers are cached.
"""
import asyncio
import logging
import time
from collections import defaultdict
from typing import AsyncIterator, Dict, List, Optional

from cache import ResponseCache, make_key
from config import Settings
from providers import Msg, Provider, ProviderError

log = logging.getLogger("router")


class Metrics:
    def __init__(self) -> None:
        self.started = time.time()
        self.requests = 0
        self.successes = 0
        self.cache_hits = 0
        self.by_provider: Dict[str, dict] = defaultdict(
            lambda: {"attempts": 0, "successes": 0, "failures": 0, "ttft_ms_sum": 0, "total_ms_sum": 0})

    def snapshot(self) -> dict:
        prov = {}
        for name, m in self.by_provider.items():
            ok = m["successes"]
            prov[name] = {
                "attempts": m["attempts"], "successes": ok, "failures": m["failures"],
                "avg_ttft_ms": round(m["ttft_ms_sum"] / ok) if ok else None,
                "avg_total_ms": round(m["total_ms_sum"] / ok) if ok else None,
            }
        return {
            "uptime_seconds": round(time.time() - self.started), "requests": self.requests,
            "successes": self.successes, "cache_hits": self.cache_hits,
            "success_rate": round(self.successes / self.requests, 3) if self.requests else None,
            "providers": prov,
        }


class AllProvidersFailed(Exception):
    pass


class Router:
    def __init__(self, settings: Settings, providers: Dict[str, Provider], cache: ResponseCache):
        self.s, self.providers, self.cache = settings, providers, cache
        self.metrics = Metrics()
        self._cooldown: Dict[str, tuple] = {}  # provider -> (until_ts, reason)

    # ---------- helpers ----------
    def chain(self, forced: Optional[str]) -> List[Provider]:
        if forced:
            p = self.providers.get(forced)
            return [p] if p else []
        return [self.providers[n] for n in self.s.order if n in self.providers]

    def cooldown_remaining(self, name: str) -> float:
        until, _ = self._cooldown.get(name, (0, ""))
        return max(0.0, until - time.time())

    def _set_cooldown(self, name: str, seconds: float, reason: str) -> None:
        if seconds > 0:
            self._cooldown[name] = (time.time() + seconds, reason)

    def cache_key(self, kind: str, system: str, messages: List[Msg], max_tokens: int,
                  temperature: Optional[float], json_mode: bool, chain: List[Provider]) -> str:
        return make_key({
            "kind": kind, "system": system, "messages": messages, "max_tokens": max_tokens,
            "temperature": temperature, "json_mode": json_mode,
            "chain": [(p.name, p.models) for p in chain if p.configured],
        })

    # ---------- main entry ----------
    async def stream(self, *, kind: str, system: str, messages: List[Msg], max_tokens: int,
                     temperature: Optional[float], forced: Optional[str] = None, json_mode: bool = False,
                     use_cache: bool = True) -> AsyncIterator[dict]:
        t0 = time.perf_counter()
        self.metrics.requests += 1
        chain = self.chain(forced)
        key = self.cache_key(kind, system, messages, max_tokens, temperature, json_mode, chain)

        # 1) cache
        if use_cache:
            hit = await self.cache.get(key)
            if hit:
                self.metrics.cache_hits += 1
                self.metrics.successes += 1
                text = hit["text"]
                ms = int((time.perf_counter() - t0) * 1000)
                log.info("cache hit provider=%s model=%s", hit["provider"], hit["model"])
                yield {"event": "meta", "provider": hit["provider"], "model": hit["model"], "cached": True,
                       "ttft_ms": ms, "attempts": []}
                for i in range(0, len(text), 64):
                    yield {"event": "token", "text": text[i:i + 64]}
                yield {"event": "done", "provider": hit["provider"], "model": hit["model"], "cached": True,
                       "ttft_ms": ms, "total_ms": int((time.perf_counter() - t0) * 1000), "attempts": []}
                return

        # 2) pick candidates
        configured = [p for p in chain if p.configured]
        if forced:
            candidates = configured
        else:
            candidates = [p for p in configured if self.cooldown_remaining(p.name) <= 0] or configured
        attempts: List[dict] = []
        if not configured:
            msg = (f"Provider '{forced}' is not configured (missing API key)." if forced
                   else "No providers are configured. Add at least one API key to backend/.env.")
            yield {"event": "error", "message": msg, "code": "no_provider", "attempts": attempts}
            return

        deadline = t0 + self.s.total_timeout
        for prov in candidates:
            if time.perf_counter() > deadline:
                attempts.append({"provider": prov.name, "ok": False, "error": "total timeout reached", "ms": 0})
                break
            async for ev in self._try_provider(prov, system, messages, max_tokens, temperature, json_mode, deadline, attempts, t0):
                if ev["event"] == "_final_text":
                    text = ev["text"]
                    await self.cache.set(key, {"text": text, "provider": ev["provider"], "model": ev["model"]})
                    continue
                yield ev
                if ev["event"] in ("done", "error"):
                    return
            # _try_provider ended without done/error => provider failed before first token, try next
            nxt = next((c for c in candidates[candidates.index(prov) + 1:]), None)
            if nxt:
                yield {"event": "fallback", "failed": prov.name, "next": nxt.name, "error": attempts[-1]["error"]}

        summary = "; ".join(f"{a['provider']}: {a['error']}" for a in attempts if not a["ok"]) or "no provider responded"
        log.error("all providers failed: %s", summary)
        yield {"event": "error", "message": f"All providers failed. {summary}", "code": "all_failed", "attempts": attempts}

    async def _try_provider(self, prov: Provider, system, messages, max_tokens, temperature, json_mode,
                            deadline, attempts: List[dict], t0: float) -> AsyncIterator[dict]:
        """Async generator. Yields events if the provider answers; yields nothing if it fails pre-token."""
        m = self.metrics.by_provider[prov.name]
        last_kind = ""
        for model in prov.models:
            m["attempts"] += 1
            a_start = time.perf_counter()
            agen = prov.stream(model, system, messages, max_tokens, temperature, json_mode)
            parts: List[str] = []
            first = True
            ttft_ms = 0
            try:
                while True:
                    remaining = deadline - time.perf_counter()
                    if remaining <= 0:
                        raise ProviderError("timeout", "total request timeout reached")
                    wait = min(self.s.first_token_timeout if first else self.s.read_timeout, remaining)
                    try:
                        piece = await asyncio.wait_for(agen.__anext__(), timeout=wait)
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        raise ProviderError("timeout", f"no {'first token' if first else 'data'} within {wait:.0f}s")
                    if first:
                        first = False
                        ttft_ms = int((time.perf_counter() - t0) * 1000)
                        attempts.append({"provider": prov.name, "model": model, "ok": True, "error": None,
                                         "ms": int((time.perf_counter() - a_start) * 1000)})
                        yield {"event": "meta", "provider": prov.name, "model": model, "cached": False,
                               "ttft_ms": ttft_ms, "attempts": list(attempts)}
                    parts.append(piece)
                    yield {"event": "token", "text": piece}
                if first:
                    raise ProviderError("empty", "provider returned no text")
            except ProviderError as err:
                await agen.aclose()
                if not first:  # committed: report, never switch mid-answer
                    m["failures"] += 1
                    log.error("provider=%s model=%s failed mid-stream: %s", prov.name, model, err)
                    yield {"event": "error", "message": f"{prov.name} stopped mid-response: {err.message}",
                           "code": "mid_stream", "partial": "".join(parts), "provider": prov.name, "model": model,
                           "attempts": list(attempts)}
                    return
                m["failures"] += 1
                attempts.append({"provider": prov.name, "model": model, "ok": False, "error": str(err),
                                 "ms": int((time.perf_counter() - a_start) * 1000)})
                log.warning("provider=%s model=%s failed: %s", prov.name, model, err)
                last_kind = err.kind
                if err.kind == "auth":
                    self._set_cooldown(prov.name, self.s.auth_cooldown, "auth")
                    return
                if err.kind in ("model", "rate_limit") and model != prov.models[-1]:
                    continue  # another model on the same provider may still work
                if err.kind == "rate_limit":
                    self._set_cooldown(prov.name, err.retry_after or self.s.rate_limit_cooldown, "rate_limit")
                return
            except (asyncio.CancelledError, GeneratorExit):
                await agen.aclose()
                raise
            # success
            total_ms = int((time.perf_counter() - t0) * 1000)
            text = "".join(parts)
            m["successes"] += 1
            m["ttft_ms_sum"] += ttft_ms
            m["total_ms_sum"] += total_ms
            self.metrics.successes += 1
            log.info("served by provider=%s model=%s ttft=%dms total=%dms chars=%d", prov.name, model, ttft_ms, total_ms, len(text))
            yield {"event": "_final_text", "text": text, "provider": prov.name, "model": model}
            yield {"event": "done", "provider": prov.name, "model": model, "cached": False,
                   "ttft_ms": ttft_ms, "total_ms": total_ms, "attempts": list(attempts)}
            return
