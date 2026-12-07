"""FastAPI entrypoint: /chat (SSE), /extract, /health, diagnostics."""
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator, List

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError

from cache import ResponseCache
from config import Settings, get_settings
from providers import ProviderError, build_providers, make_client
from router import Router
from schemas import (Attempt, ChatRequest, ChatResponse, ExtractedData, ExtractRequest, ExtractResponse)

EXTRACT_SYSTEM = (
    "You extract structured data from text. Reply with ONE JSON object and nothing else (no markdown, no prose). "
    'Keys: "name" (string, person who is the subject or payer), "amount" (number, no currency symbols or commas), '
    '"date" (string exactly as written in the text), "currency" (ISO code like INR/USD if stated or clearly implied, '
    'rupees = INR). Use null for anything not present in the text. Example: input "Rahul paid 500 rupees on 3 Dec" -> '
    '{"name":"Rahul","amount":500,"date":"3 Dec","currency":"INR"}'
)


def setup_logging(level: str) -> None:
    logging.basicConfig(level=level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # keep URLs/headers out of logs
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def parse_json_object(text: str) -> dict:
    """Tolerant JSON extraction: strips code fences / surrounding prose."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ValueError("no JSON object found in model output")
        obj = json.loads(m.group(0))
    if not isinstance(obj, dict):
        raise ValueError("model output is not a JSON object")
    return obj


def create_app(settings: Settings | None = None, router: Router | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)
    log = logging.getLogger("app")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if router is None:
            client = make_client(settings)
            cache = ResponseCache(settings.cache_db_path, settings.cache_ttl_seconds,
                                  settings.cache_max_entries, settings.cache_enabled)
            app.state.router = Router(settings, build_providers(settings, client), cache)
            app.state.client = client
        else:
            app.state.router = router
            app.state.client = None
        for name, p in app.state.router.providers.items():
            log.info("provider %-6s configured=%s models=%s", name, p.configured, p.models)
        yield
        if app.state.client:
            await app.state.client.aclose()
        app.state.router.cache.close()

    app = FastAPI(title="Relay LLM Service", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.origins,
        allow_origin_regex=settings.allowed_origin_regex or None,
        allow_methods=["*"], allow_headers=["*"], expose_headers=["*"],
    )

    def get_router(request: Request) -> Router:
        return request.app.state.router

    def build_messages(req: ChatRequest) -> List[dict]:
        hist = [m.model_dump() for m in req.history][-settings.max_history_messages:] if settings.max_history_messages else []
        return hist + [{"role": "user", "content": req.message}]

    # ---------------- /chat ----------------
    @app.post("/chat")
    async def chat(req: ChatRequest, request: Request):
        r = get_router(request)
        if len(req.message) > settings.max_message_chars:
            raise HTTPException(413, f"message exceeds {settings.max_message_chars} characters")
        messages = build_messages(req)
        kwargs = dict(
            kind="chat", system=settings.system_prompt, messages=messages,
            max_tokens=req.max_tokens or settings.max_output_tokens,
            temperature=req.temperature if req.temperature is not None else settings.temperature,
            forced=req.provider, use_cache=req.use_cache,
        )

        if not req.stream:
            text, meta, done, err = [], {}, {}, None
            async for ev in r.stream(**kwargs):
                if ev["event"] == "token":
                    text.append(ev["text"])
                elif ev["event"] == "meta":
                    meta = ev
                elif ev["event"] == "done":
                    done = ev
                elif ev["event"] == "error":
                    err = ev
            if err:
                status = 503 if err["code"] in ("no_provider", "all_failed") else 502
                return JSONResponse(status_code=status, content={"detail": err["message"], "attempts": err["attempts"]})
            return ChatResponse(text="".join(text), provider=done["provider"], model=done["model"], cached=done["cached"],
                                ttft_ms=done["ttft_ms"], total_ms=done["total_ms"],
                                attempts=[Attempt(**a) for a in done["attempts"]])

        async def gen() -> AsyncIterator[str]:
            try:
                async for ev in r.stream(**kwargs):
                    yield sse(ev["event"], {k: v for k, v in ev.items() if k != "event"})
            except Exception as exc:  # last-resort guard; never leak a traceback to the client
                log.exception("unhandled error while streaming")
                yield sse("error", {"message": "Internal server error", "code": "internal", "attempts": []})

        return StreamingResponse(gen(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"})

    # ---------------- /extract ----------------
    @app.post("/extract", response_model=ExtractResponse)
    async def extract(req: ExtractRequest, request: Request):
        r = get_router(request)
        if len(req.text) > settings.max_message_chars:
            raise HTTPException(413, f"text exceeds {settings.max_message_chars} characters")
        t0 = time.perf_counter()
        base = dict(kind="extract", system=EXTRACT_SYSTEM, messages=[{"role": "user", "content": req.text}],
                    max_tokens=300, temperature=0.0, json_mode=True)
        # Validation failure on one provider's output => try the next provider (forced stays forced).
        order = [req.provider] if req.provider else [p.name for p in r.chain(None) if p.configured]
        if not order:
            raise HTTPException(503, "No providers are configured. Add at least one API key to backend/.env.")
        errors = []
        for name in order:
            text, final, err = [], {}, None
            async for ev in r.stream(forced=name, use_cache=req.use_cache, **base):
                if ev["event"] == "token":
                    text.append(ev["text"])
                elif ev["event"] == "done":
                    final = ev
                elif ev["event"] == "error":
                    err = ev["message"]
            if err:
                errors.append(f"{name}: {err}")
                continue
            try:
                data = ExtractedData.model_validate(parse_json_object("".join(text)))
            except (ValueError, ValidationError) as exc:
                errors.append(f"{name}: invalid structured output ({str(exc)[:120]})")
                log.warning("extract validation failed provider=%s: %s", name, exc)
                continue
            return ExtractResponse(data=data, provider=final["provider"], model=final["model"], cached=final["cached"],
                                   total_ms=int((time.perf_counter() - t0) * 1000))
        raise HTTPException(502, "Extraction failed. " + " | ".join(errors))

    # ---------------- /health & diagnostics ----------------
    @app.get("/health")
    async def health(request: Request):
        r = get_router(request)
        provs = {
            n: {"configured": p.configured, "models": p.models if p.configured else [],
                "cooldown_seconds": round(r.cooldown_remaining(n))}
            for n, p in r.providers.items()
        }
        any_ok = any(v["configured"] for v in provs.values())
        return {"status": "ok" if any_ok else "degraded", "providers": provs, "fallback_order": settings.order,
                "cache": await r.cache.stats(),
                "detail": None if any_ok else "No provider API keys configured"}

    @app.get("/metrics")
    async def metrics(request: Request):
        return get_router(request).metrics.snapshot()

    @app.post("/diagnostics/{provider}")
    async def diagnose(provider: str, request: Request):
        """Live probe of one provider: sends a tiny prompt to each configured model, bypassing cache and fallback."""
        r = get_router(request)
        p = r.providers.get(provider)
        if not p:
            raise HTTPException(404, f"unknown provider '{provider}'")
        if not p.configured:
            return {"provider": provider, "configured": False, "results": [], "hint": f"Set {provider.upper()}_API_KEY"}
        results = []
        for model in p.models:
            t0 = time.perf_counter()
            entry = {"model": model}
            try:
                parts = []
                async for piece in p.stream(model, "Reply with the single word: pong", [{"role": "user", "content": "ping"}], 64):
                    if not parts:
                        entry["ttft_ms"] = int((time.perf_counter() - t0) * 1000)
                    parts.append(piece)
                entry.update(ok=bool(parts), reply=("".join(parts))[:80], total_ms=int((time.perf_counter() - t0) * 1000))
                if not parts:
                    entry["error"] = "empty response"
            except ProviderError as exc:
                entry.update(ok=False, error=str(exc), total_ms=int((time.perf_counter() - t0) * 1000))
            results.append(entry)
        return {"provider": provider, "configured": True, "results": results}

    @app.get("/providers/{provider}/models")
    async def provider_models(provider: str, request: Request):
        p = get_router(request).providers.get(provider)
        if not p:
            raise HTTPException(404, f"unknown provider '{provider}'")
        if not p.configured:
            raise HTTPException(400, f"{provider} is not configured")
        try:
            return {"provider": provider, "models": await p.list_models()}
        except ProviderError as exc:
            raise HTTPException(502, str(exc))

    @app.get("/")
    async def root():
        return {"service": "Relay LLM Service", "docs": "/docs", "health": "/health"}

    return app


app = create_app()
