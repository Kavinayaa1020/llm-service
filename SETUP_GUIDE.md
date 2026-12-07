# Setup guide (Windows, PowerShell, Python 3.11, VS Code)

Open the extracted `llm-service` folder in VS Code and use **two** terminals (Terminal → New Terminal).

## 0. One-time prerequisites
- Python 3.11 (`py -3.11 --version` should print 3.11.x)
- Node.js 18 or newer (`node --version`)
- API keys: Gemini (aistudio.google.com), Groq (console.groq.com), NVIDIA (build.nvidia.com). You can start with only one key; missing providers are skipped.

## 1. Backend (Terminal 1)
```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
# If activation is blocked:  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env        # paste GEMINI_API_KEY, GROQ_API_KEY, NVIDIA_API_KEY, save
python diagnose.py  # live test of every configured provider and model
uvicorn main:app --reload --port 8000
```
Leave it running. Docs UI: http://localhost:8000/docs

## 2. Frontend (Terminal 2)
```powershell
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. The dev backend URL is in `frontend/.env.development` (`VITE_API_URL=http://localhost:8000`).

## 3. Test the API from PowerShell (Terminal 3, or reuse one)
```powershell
# health
Invoke-RestMethod http://localhost:8000/health | ConvertTo-Json -Depth 5

# streaming chat (curl.exe, not the PowerShell alias). Watch tokens arrive.
'{"message":"Explain DNS in two sentences"}' | curl.exe -N -X POST http://localhost:8000/chat -H "Content-Type: application/json" --data-binary "@-"

# same request again: the first event has "cached": true
# one JSON response instead of a stream
'{"message":"hello","stream":false}' | curl.exe -X POST http://localhost:8000/chat -H "Content-Type: application/json" --data-binary "@-"

# structured extraction
'{"text":"Rahul paid 500 rupees on 3 Dec"}' | curl.exe -X POST http://localhost:8000/extract -H "Content-Type: application/json" --data-binary "@-"

# force one provider (no fallback) / probe one provider
'{"message":"hi","provider":"groq","stream":false}' | curl.exe -X POST http://localhost:8000/chat -H "Content-Type: application/json" --data-binary "@-"
Invoke-RestMethod -Method Post http://localhost:8000/diagnostics/gemini | ConvertTo-Json -Depth 5
```

## 4. Tests and benchmark
```powershell
cd backend
pip install -r requirements-dev.txt
pytest                                   # 48 tests, no network or keys needed
python benchmark.py --runs 5 --update-readme ../README.md   # needs the server running + real keys
cd ..\frontend
npm test
npm run build
```
`benchmark.py` forces each provider separately with the cache bypassed and writes real measurements into the README table (and `benchmark_results.json`). Do not hand-edit those numbers.

## 5. Replacing a model (no Python edits)
Providers retire models. Symptoms: `model unavailable` in the chat's route chips, or `python diagnose.py` reporting HTTP 404 / "decommissioned".
```powershell
cd backend
python diagnose.py --list-models groq     # lists model IDs your key can use
notepad .env                              # change e.g. GROQ_MODEL=...  (and optionally GROQ_MODEL_FALLBACKS=a,b)
# restart uvicorn
python diagnose.py groq
```
Same for `GEMINI_MODEL` / `NVIDIA_MODEL`. Base URLs (`*_BASE_URL`), provider order (`PROVIDER_ORDER`), timeouts, token limit, cache TTL and size are also in `.env`.

## 6. Docker (backend)
Needs Docker Desktop. `backend\.env` must exist (step 1).
```powershell
docker compose up --build            # from the llm-service folder
# in another terminal:
Invoke-RestMethod http://localhost:8000/health
'{"text":"Rahul paid 500 rupees on 3 Dec"}' | curl.exe -X POST http://localhost:8000/extract -H "Content-Type: application/json" --data-binary "@-"
docker compose down
```
Without compose: `docker build -t relay-backend ./backend` then `docker run --rm -p 8000:8000 --env-file backend/.env relay-backend`.

## 7. Deploy the backend to Render (free instance)
1. Push this folder to a GitHub repo (the root `.gitignore` already excludes `.env`).
2. render.com → New → **Web Service** → pick the repo → instance type **Free**.
3. Settings:
   - **Root Directory:** `backend`
   - **Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/health`
4. Environment variables (Environment tab):

| Variable | Value |
|---|---|
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `NVIDIA_API_KEY` | your keys |
| `PYTHON_VERSION` | `3.11.9` |
| `ALLOWED_ORIGINS` | your Vercel URL, e.g. `https://relay-yourname.vercel.app` (no trailing slash; comma-separate several) |
| optional | any model/timeout variable from `.env.example` |

(Alternatively use the included `render.yaml` Blueprint.) The free service sleeps after 15 minutes; the first request afterwards takes about a minute. The UI shows "Waking up the server, please wait". The SQLite cache lives on Render's ephemeral disk, so it resets on every restart or redeploy; that is expected. If Render asks for a credit card, tell your instructor before adding one.

Check it: `Invoke-RestMethod https://YOUR-SERVICE.onrender.com/health`

## 8. Deploy the frontend to Vercel (optional bonus)
1. vercel.com → Add New → Project → import the same repo.
2. **Root Directory:** `frontend`. Framework preset: Vite (build `npm run build`, output `dist`).
3. Environment variable: `VITE_API_URL` = `https://YOUR-SERVICE.onrender.com` (no trailing slash). It is read at **build time**, so redeploy after changing it.
4. Deploy, then copy the Vercel URL into Render's `ALLOWED_ORIGINS` and redeploy/restart the Render service. For preview deployments you can instead set `ALLOWED_ORIGIN_REGEX=https://.*\.vercel\.app`.
5. Never put API keys in Vercel variables; only the backend URL belongs there.

## 9. Try the UI without any API keys (mock providers)
Useful to check the app works before pasting keys. Terminal A (in `backend`, venv active):
```powershell
uvicorn tests.fake_upstream:app --port 9100
```
Terminal B (in `backend`, venv active):
```powershell
$env:GEMINI_API_KEY="bad"; $env:GROQ_API_KEY="good"; $env:NVIDIA_API_KEY="good"
$env:GEMINI_BASE_URL="http://127.0.0.1:9100/gemini"; $env:GROQ_BASE_URL="http://127.0.0.1:9100/groq"; $env:NVIDIA_BASE_URL="http://127.0.0.1:9100/nvidia"
uvicorn main:app --port 8000
```
Gemini will "fail" with 401 and Groq answers, so you can watch the fallback chip in the UI. Close the terminals afterwards so the mock variables do not leak into your real runs.

## Troubleshooting
| Symptom | Fix |
|---|---|
| UI says "Can't reach the server" | Backend not running, wrong `VITE_API_URL`, or the page's origin is missing from `ALLOWED_ORIGINS`. |
| Route chip shows "key rejected" | Wrong or expired key in `.env` (that provider is paused for 5 min; restart to clear). |
| "rate limited" on Gemini | Free quota exhausted or billing needed for that model; fallback to Groq is working as designed. |
| "model unavailable" | Retired model. Use section 5. |
| Gemini/NVIDIA slow first token | Try `GEMINI_THINKING_LEVEL=minimal`; for NVIDIA pick a smaller non-reasoning model. |
| `Activate.ps1` blocked | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |
