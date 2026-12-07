"""Central configuration. Every tunable value is read from environment / .env."""
from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _split(value: str) -> List[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- provider order (comma separated, left = first tried) ---
    provider_order: str = "gemini,groq,nvidia"

    # --- Gemini ---
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_model_fallbacks: str = ""
    # Optional: minimal | low | medium | high. Empty = model default (minimal on Flash-Lite).
    gemini_thinking_level: str = ""
    # Gemini 3.x ignores custom sampling values, so temperature is only sent if you opt in.
    gemini_send_temperature: bool = False

    # --- Groq (OpenAI-compatible) ---
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-20b"
    groq_model_fallbacks: str = "openai/gpt-oss-120b"
    # gpt-oss models accept low | medium | high. Empty = do not send.
    groq_reasoning_effort: str = "low"

    # --- NVIDIA (OpenAI-compatible, build.nvidia.com) ---
    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_model: str = "nvidia/nemotron-3-nano-30b-a3b"
    nvidia_model_fallbacks: str = "openai/gpt-oss-20b,meta/llama-3.3-70b-instruct"

    # --- generation ---
    system_prompt: str = "You are a helpful, concise assistant. Answer directly and use Markdown when it helps."
    max_output_tokens: int = Field(1024, ge=16, le=8192)
    temperature: float = Field(0.5, ge=0.0, le=2.0)
    max_history_messages: int = Field(20, ge=0, le=100)
    max_message_chars: int = Field(8000, ge=100)

    # --- timeouts (seconds) ---
    connect_timeout: float = 5.0
    read_timeout: float = 30.0          # max silence between chunks
    first_token_timeout: float = 15.0   # max wait for the first token before falling back
    total_timeout: float = 90.0

    # --- cooldowns after hard failures (seconds); avoids wasting latency on a dead provider ---
    auth_cooldown: float = 300.0
    rate_limit_cooldown: float = 30.0

    # --- cache ---
    cache_enabled: bool = True
    cache_db_path: str = "data/cache.db"
    cache_ttl_seconds: int = Field(3600, ge=1)
    cache_max_entries: int = Field(1000, ge=1)

    # --- http / server ---
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    allowed_origin_regex: str = ""
    log_level: str = "INFO"

    @property
    def origins(self) -> List[str]:
        return _split(self.allowed_origins)

    @property
    def order(self) -> List[str]:
        return [p.lower() for p in _split(self.provider_order)]

    def models_for(self, provider: str) -> List[str]:
        primary = getattr(self, f"{provider}_model")
        extra = _split(getattr(self, f"{provider}_model_fallbacks"))
        seen, out = set(), []
        for m in [primary, *extra]:
            if m and m not in seen:
                seen.add(m)
                out.append(m)
        return out

    def key_for(self, provider: str) -> str:
        return getattr(self, f"{provider}_api_key").strip()

    def base_url_for(self, provider: str) -> str:
        return getattr(self, f"{provider}_base_url").rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()
