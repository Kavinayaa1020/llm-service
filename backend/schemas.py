"""Pydantic request / response models."""
from typing import List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    history: List[Message] = Field(default_factory=list)
    provider: Optional[Literal["gemini", "groq", "nvidia"]] = None  # force one provider (no fallback)
    use_cache: bool = True          # false = skip cache read (used by "regenerate")
    stream: bool = True             # false = single JSON response
    max_tokens: Optional[int] = Field(None, ge=16, le=8192)
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0)

    @field_validator("message")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("message must not be blank")
        return v


class ExtractRequest(BaseModel):
    text: str = Field(..., min_length=1)
    provider: Optional[Literal["gemini", "groq", "nvidia"]] = None
    use_cache: bool = True

    @field_validator("text")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("text must not be blank")
        return v


class ExtractedData(BaseModel):
    """Structured fields the model must return."""
    name: Optional[str] = None
    amount: Optional[Union[int, float]] = None
    date: Optional[str] = None
    currency: Optional[str] = None

    @field_validator("amount", mode="before")
    @classmethod
    def clean_amount(cls, v):
        if isinstance(v, str):
            v = v.replace(",", "").strip()
            if not v:
                return None
            f = float(v)
            return int(f) if f.is_integer() else f
        if isinstance(v, float) and v.is_integer():
            return int(v)
        return v


class ExtractResponse(BaseModel):
    data: ExtractedData
    provider: str
    model: str
    cached: bool
    total_ms: int


class Attempt(BaseModel):
    provider: str
    model: Optional[str] = None
    ok: bool
    error: Optional[str] = None
    ms: int = 0


class ChatResponse(BaseModel):
    text: str
    provider: str
    model: str
    cached: bool
    ttft_ms: int
    total_ms: int
    attempts: List[Attempt] = Field(default_factory=list)
