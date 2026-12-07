# Relay: multi-provider LLM service

A FastAPI backend that streams chat answers token by token and falls back automatically **Gemini → Groq → NVIDIA**, plus a React chat interface. Built for the C3 Labs *Lab 1 / Milestone M1* assignment.

```
llm-service/
├── backend/    FastAPI service (main.py, providers.py, router.py, cache.py, config.py, schemas.py, tests/, Dockerfile)
├── frontend/   React + Vite chat UI
├── docker-compose.yml, render.yaml, SETUP_GUIDE.md
```

**Start here:** [SETUP_GUIDE.md](SETUP_GUIDE.md) has the exact Windows / PowerShell commands, Docker, Render and Vercel steps.

## What it does

| Part | Behaviour |
|---|---|
| `POST /chat` | Streams Server-Sent Events: `meta` (provider, model, cached, first-token time), many `token` events, then `done` (total time). `"stream": false` returns one JSON object instead. |
| `POST /extract` | Unstructured text in, validated JSON out (`name`, `amount`, `date`, `currency`). "Rahul paid 500 rupees on 3 Dec" returns `{"name":"Rahul","amount":500,"date":"3 Dec","currency":"INR"}`. If a provider returns invalid JSON, the next provider is tried. |
| `GET /health` | Backend status, per-provider key/model/cooldown state, cache statistics. |
| `POST /diagnostics/{provider}` | Live probe of every configured model for one provider. |
| `GET /providers/{provider}/models` | Lists model IDs your key can see (to replace retired models). |
| `GET /metrics` | In-memory success rate and average TTFT/total time per provider since start-up. |
| Fallback router | Tries providers in `PROVIDER_ORDER`. A provider is only abandoned **before its first token**. After the first token the answer is committed to that provider; a later failure is shown as an error with the partial text kept, never spliced with another provider. |
| Cache | SQLite, configurable TTL and max entries. The key hashes system prompt, full conversation, token limit, temperature, JSON mode and the configured provider/model chain, so a different conversation can never receive the wrong answer. Only complete answers are cached. Cached replies are flagged `cached: true` and shown with a "Cached" badge. "Regenerate" bypasses the cache. |

### Speed-related design
Async `httpx` with one pooled keep-alive client; streaming end to end; small default models; `max_output_tokens` cap; Gemini Flash-Lite and Groq `reasoning_effort=low` for low first-token latency; a first-token timeout (default 15 s) so a hung provider cannot stall the chain; auth/rate-limited providers are skipped for a cooldown instead of being retried on every request. All timeouts and limits are `.env` values.

## Models used by default (verified 2026-12-07)

| Provider | Default | Why | Source checked |
|---|---|---|---|
| Gemini | `gemini-3.5-flash-lite` | GA since 2026-07-21, low-latency Flash-Lite tier, defaults to minimal thinking. `gemini-2.5-flash` is deprecated and auto-routes to this model; `gemini-2.5-flash-lite` has a published shutdown date (2026-10-16). | Google AI / Vertex model docs and deprecations page |
| Groq | `openai/gpt-oss-20b` (fallback `openai/gpt-oss-120b`) | Listed under Production models. Groq deprecated `llama-3.1-8b-instant` and `llama-3.3-70b-versatile` for free/developer tiers (shutdown 2026-08-16) and recommends these. | console.groq.com/docs/models and /deprecations |
| NVIDIA | `nvidia/nemotron-3-nano-30b-a3b` (fallbacks `openai/gpt-oss-20b`, `meta/llama-3.3-70b-instruct`) | Small MoE (about 3B active parameters) chosen for latency. | See caveat below |

**Caveats, stated plainly**
- The NVIDIA catalogue changes often and which "free endpoints" work depends on your account. Third-party reports from late 2026 disagree about whether some small models (for example `meta/llama-3.1-8b-instruct`, `openai/gpt-oss-20b`) are still free endpoints. I could not confirm the NVIDIA default against a live key. Run `python diagnose.py --list-models nvidia` and set `NVIDIA_MODEL` to a model your key can use.
- A valid API key does not imply free quota. Gemini in particular may require billing for some models; the reference backend's own README records Gemini failing for that reason. In that case the router simply falls through to Groq.
- Providers can retire any model at any time. To change a model, edit `backend/.env` only (see SETUP_GUIDE "Replacing a model").

## Latency benchmark

<!-- BENCHMARK:START -->
**Not measured yet.** I had no API keys, so no real numbers exist. After adding your keys and starting the backend, run:

`python benchmark.py --runs 5 --update-readme ../README.md`

and this table will be filled with your real measurements (TTFT, total time, success rate, model used).
<!-- BENCHMARK:END -->

## Tests and verification

Backend: `cd backend; pytest` (48 tests). Frontend: `cd frontend; npm test` (16 component/parser tests; 3 more live tests run when `LIVE_API_URL` is set).

What was actually run when this package was built:
- Backend: dependency install, `compileall`, all 48 tests (fallback chains, no mid-stream switching, first-token timeout, cache hit/expiry/eviction/key separation, extract validation, malformed input, missing keys, CORS, provider request shapes and error classification).
- Real HTTP end to end: the backend was run with `uvicorn` against a local mock of the three provider APIs (`backend/tests/fake_upstream.py`): `/health`, SSE streaming, a 401 from Gemini falling back to Groq, cache hit, regenerate bypass, `/extract`, forced provider, diagnostics, CORS, `benchmark.py`, no key leakage in logs.
- Frontend: `npm ci`, production build, component tests, and the real `streamChat` client against the running backend (incremental token arrival, cache flag, error handling).

**Not verified (be aware):**
- **No live calls to Gemini, Groq or NVIDIA were made** (no keys in the build environment, and the sandbox cannot reach those hosts). Request/response parsing is tested against the documented formats with mocks. Run `python diagnose.py` with your keys to confirm each provider.
- **Docker image was not built or run** (Docker is not available in the build environment). The Dockerfile uses only standard steps; the same start command was tested directly with uvicorn.
- Render and Vercel deployments were not performed.
- The UI was not visually inspected in a real browser (no browser available); behaviour is covered by jsdom tests and the production build.

## Provenance
The two reference repositories (`llm-backend-service`, `llm-studio-frontend`) were read for architecture only (config, provider routing, cache, SSE shape). No code was copied; this is an independent implementation and neither repo ships a licence file. The frontend has its own design (provider route trail, own theme and layout).
