
"""Provider adapters (Gemini, Groq, NVIDIA). Each exposes an async token stream.

Groq and NVIDIA share one OpenAI-compatible adapter; Gemini uses its native REST API.
API keys are only ever placed in request headers and never logged.
"""
import json
import logging
from abc import ABC, abstractmethod
from typing import AsyncIterator, Dict, List, Optional

import httpx

from config import Settings

log = logging.getLogger("providers")

Msg = Dict[str, str]  # {"role": "user"|"assistant", "content": "..."}


class ProviderError(Exception):
    """Normalised provider failure. `kind` drives routing decisions."""

    def __init__(self, kind: str, message: str, status: Optional[int] = None, retry_after: Optional[float] = None):
        super().__init__(message)
        self.kind, self.message, self.status, self.retry_after = kind, message, status, retry_after

    def __str__(self) -> str:
        return f"{self.kind}: {self.message}"


def _classify(status: int, body: str, retry_after: Optional[float]) -> ProviderError:
    snippet = " ".join(body.split())[:300]
    if status in (401, 403):
        return ProviderError("auth", f"HTTP {status} - API key rejected or not permitted. {snippet}", status)
    if status == 429:
        return ProviderError("rate_limit", f"HTTP 429 - rate limited / quota exhausted. {snippet}", status, retry_after)
    if status in (404, 410):
        return ProviderError("model", f"HTTP {status} - model not found or retired. {snippet}", status)
    if status in (400, 422):
        low = body.lower()
        kind = "model" if ("model" in low and any(w in low for w in ("not found", "decommission", "deprecat", "does not exist", "unsupported", "not supported"))) else "bad_request"
        return ProviderError(kind, f"HTTP {status} - {snippet}", status)
    if status >= 500:
        return ProviderError("server", f"HTTP {status} - provider error. {snippet}", status)
    return ProviderError("server", f"HTTP {status} - {snippet}", status)


def _retry_after(resp: httpx.Response) -> Optional[float]:
    try:
        return float(resp.headers.get("retry-after", ""))
    except ValueError:
        return None


class Provider(ABC):
    name: str = ""

    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.s, self.client = settings, client
        self.api_key = settings.key_for(self.name)
        self.base_url = settings.base_url_for(self.name)
        self.models = settings.models_for(self.name)

    @property
    def configured(self) -> bool:
        return bool(self.api_key) and bool(self.models)

    @abstractmethod
    def _request(self, model: str, system: str, messages: List[Msg], max_tokens: int,
                 temperature: Optional[float], json_mode: bool) -> tuple:
        """Return (url, headers, json_body)."""

    @abstractmethod
    def _parse_event(self, data: dict) -> str:
        """Extract visible text from one decoded SSE JSON event."""

    async def stream(self, model: str, system: str, messages: List[Msg], max_tokens: int,
                     temperature: Optional[float] = None, json_mode: bool = False) -> AsyncIterator[str]:
        url, headers, body = self._request(model, system, messages, max_tokens, temperature, json_mode)
        try:
            async with self.client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code != 200:
                    text = (await resp.aread()).decode("utf-8", "replace")
                    raise _classify(resp.status_code, text, _retry_after(resp))
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload or payload == "[DONE]":
                        continue
                    try:
                        data = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(data, dict) and data.get("error"):
                        err = data["error"]
                        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                        raise ProviderError("server", msg[:300])
                    piece = self._parse_event(data)
                    if piece:
                        yield piece
        except ProviderError:
            raise
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", f"{type(exc).__name__}: no response within the configured timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("network", f"{type(exc).__name__}: {exc}"[:300]) from exc

    async def list_models(self) -> List[str]:
        raise ProviderError("bad_request", "model listing not supported")


class GeminiProvider(Provider):
    name = "gemini"

    def _request(self, model, system, messages, max_tokens, temperature, json_mode):
        contents = [
            {"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]}
            for m in messages
        ]
        gen: dict = {"maxOutputTokens": max_tokens}
        if temperature is not None and self.s.gemini_send_temperature:
            gen["temperature"] = temperature
        if self.s.gemini_thinking_level:
            gen["thinkingConfig"] = {"thinkingLevel": self.s.gemini_thinking_level.lower()}
        if json_mode:
            gen["responseMimeType"] = "application/json"
        body: dict = {"contents": contents, "generationConfig": gen}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        url = f"{self.base_url}/models/{model}:streamGenerateContent?alt=sse"
        return url, {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}, body

    def _parse_event(self, data: dict) -> str:
        out = []
        for cand in data.get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                if part.get("thought"):
                    continue
                if part.get("text"):
                    out.append(part["text"])
        return "".join(out)

    async def list_models(self) -> List[str]:
        r = await self.client.get(f"{self.base_url}/models?pageSize=200", headers={"x-goog-api-key": self.api_key})
        if r.status_code != 200:
            raise _classify(r.status_code, r.text, None)
        return sorted(m["name"].removeprefix("models/") for m in r.json().get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", []))


class OpenAICompatProvider(Provider):
    """Groq and NVIDIA (both implement POST /chat/completions with SSE)."""

    def __init__(self, name: str, settings: Settings, client: httpx.AsyncClient):
        self.name = name
        super().__init__(settings, client)

    def _request(self, model, system, messages, max_tokens, temperature, json_mode):
        msgs = ([{"role": "system", "content": system}] if system else []) + list(messages)
        body: dict = {"model": model, "messages": msgs, "stream": True}
        if self.name == "groq":
            body["max_completion_tokens"] = max_tokens
            if self.s.groq_reasoning_effort and model.startswith("openai/gpt-oss"):
                body["reasoning_effort"] = self.s.groq_reasoning_effort
            if json_mode:
                body["response_format"] = {"type": "json_object"}
        else:
            body["max_tokens"] = max(max_tokens, 4096)
            if self.name == "nvidia":
                body["reasoning_budget"] = 1024
                body["chat_template_kwargs"] = {"enable_thinking": True}
        if temperature is not None:
            body["temperature"] = temperature
        return f"{self.base_url}/chat/completions", {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, body

    def _parse_event(self, data: dict) -> str:
        out = []
        for choice in data.get("choices") or []:
            delta = choice.get("delta") or {}
            if delta.get("content"):  # reasoning tokens arrive in other fields and are ignored
                out.append(delta["content"])
        return "".join(out)

    async def list_models(self) -> List[str]:
        r = await self.client.get(f"{self.base_url}/models", headers={"Authorization": f"Bearer {self.api_key}"})
        if r.status_code != 200:
            raise _classify(r.status_code, r.text, None)
        return sorted(m["id"] for m in r.json().get("data", []))


def build_providers(settings: Settings, client: httpx.AsyncClient) -> Dict[str, Provider]:
    return {
        "gemini": GeminiProvider(settings, client),
        "groq": OpenAICompatProvider("groq", settings, client),
        "nvidia": OpenAICompatProvider("nvidia", settings, client),
    }


def make_client(settings: Settings) -> httpx.AsyncClient:
    """One pooled, keep-alive client shared by all providers (connection reuse)."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.read_timeout, connect=settings.connect_timeout),
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=20, keepalive_expiry=60),
        http2=False,
    )

