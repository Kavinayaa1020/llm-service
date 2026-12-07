"""Local stand-in for Gemini / Groq / NVIDIA APIs (real HTTP + real SSE). Dev/test only.

  uvicorn tests.fake_upstream:app --port 9100
Point the backend at it with GEMINI_BASE_URL=http://localhost:9100/gemini etc. (see SETUP_GUIDE: "Try it without API keys").
Special API keys: 'bad' -> 401, 'limited' -> 429, 'slow' -> 3s delay before first token.
"""
import asyncio
import json

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()


def _text_for(prompt: str, who: str, json_mode: bool) -> str:
    if json_mode:
        return '{"name":"Rahul","amount":500,"date":"3 Dec","currency":"INR"}'
    return f"[{who}] You said: {prompt}. This is a **mock streamed answer**.\n\n```python\nprint('hello from the mock')\n```\n\n- token by token\n- over real SSE\n"


async def _gate(key: str):
    if key == "bad":
        return JSONResponse({"error": {"message": "invalid api key"}}, status_code=401)
    if key == "limited":
        return JSONResponse({"error": {"message": "quota"}}, status_code=429, headers={"retry-after": "5"})
    if key == "slow":
        await asyncio.sleep(3)
    return None


def _chunks(text: str):
    words = text.split(" ")
    return [w + (" " if i < len(words) - 1 else "") for i, w in enumerate(words)]


@app.post("/gemini/models/{model_op}")
async def gemini(model_op: str, request: Request, x_goog_api_key: str = Header("")):
    if (r := await _gate(x_goog_api_key)):
        return r
    body = await request.json()
    prompt = body["contents"][-1]["parts"][0]["text"]
    text = _text_for(prompt, "gemini", body["generationConfig"].get("responseMimeType") == "application/json")

    async def gen():
        for c in _chunks(text):
            await asyncio.sleep(0.01)
            yield "data: " + json.dumps({"candidates": [{"content": {"role": "model", "parts": [{"text": c}]}}]}) + "\r\n\r\n"
    return StreamingResponse(gen(), media_type="text/event-stream")


def _openai(who):
    async def handler(request: Request, authorization: str = Header("")):
        if (r := await _gate(authorization.removeprefix("Bearer "))):
            return r
        body = await request.json()
        text = _text_for(body["messages"][-1]["content"], who, "response_format" in body)

        async def gen():
            yield "data: " + json.dumps({"choices": [{"delta": {"role": "assistant", "reasoning": "thinking..."}}]}) + "\n\n"
            for c in _chunks(text):
                await asyncio.sleep(0.01)
                yield "data: " + json.dumps({"choices": [{"delta": {"content": c}}]}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")
    return handler


app.post("/groq/chat/completions")(_openai("groq"))
app.post("/nvidia/chat/completions")(_openai("nvidia"))


@app.get("/{p}/models")
async def models(p: str):
    return {"data": [{"id": f"{p}-mock-model"}], "models": [{"name": f"models/{p}-mock", "supportedGenerationMethods": ["generateContent"]}]}
