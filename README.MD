# Z-Profiler

A privacy-first, read-only personal data assistant with a single chat interface. Ask about your stocks, portfolio P&L, spending, or calculations in plain language. The agent decides at question time which tools to call, streams its progress, and grounds every number in tool output.

> **Status:** working FastAPI streaming backend + React UI (`frontend/`). Read-only by design; not financial advice.

## Why this project

Most "chat with your data" demos hard-code screens and let the model guess numbers. Z-Profiler takes a different approach:

- **Nothing is predefined.** There is no stock tab or portfolio tab — the agent picks tools per question.
- **Numbers come from tools, never from the model's memory.** All arithmetic goes through `calculate`, and market prices come from live `yfinance` lookups.
- **Live execution visibility.** The UI streams agent steps and tool calls in real time (with a `Debug` toggle showing raw tool arguments and sources).
- **Model-agnostic.** Switch between NVIDIA NIM, a local Ollama model, or any OpenAI-compatible endpoint via `.env`.
- **Self-logging failures.** Missing data sources (`report_gap`), tool errors, budget exhaustion, and typed LLM errors (`llm_timeout`, `llm_auth`, `llm_rate_limit`, etc.) are logged to `backend/data/failures.jsonl`.

## Progress

- [x] Class-based backend: `LLMProvider`, `Tool`, `ToolRegistry`, `Agent`
- [x] Providers: NVIDIA NIM, Ollama, generic OpenAI-compatible (`OpenAICompatibleProvider`)
- [x] Tools: `get_stock_price` (`yfinance` + Nifty 50 / Sensex aliases), `get_portfolio`, `get_portfolio_summary` (concurrent P&L), safe `calculate`, `report_gap`
- [x] Conversation history (`history` up to 10 messages on `/chat` and `/chat/stream`)
- [x] Streaming NDJSON endpoint (`POST /chat/stream`) and `Agent.run_stream`
- [x] Loop `Budget` (`max_steps=12`, `max_tokens=20_000`, `max_seconds=45.0`) with forced tool-free wrap-up (`tool_choice="none"`) and per-request tool caching
- [x] Hardened LLM client: internal `stream=True` with wall-clock timeout (`45s`), `max_tokens=4096`, truncation guard for thinking models, no timeout retries, and typed `LLMProviderError` kinds
- [x] Failure log with PII masking (`backend/data/failures.jsonl`)
- [x] Offline test suite (`backend/tests/test_agent.py`) + query eval harness (`backend/tests/queries.json`, `test_queries.py`)
- [x] React + Vite + Tailwind streaming UI (`frontend/`) with live step/tool progress and `Debug` toggle
- [ ] Gmail search (read-only)
- [ ] Bank / UPI statement tool (CSV)
- [ ] Multi-agent workflow & model comparison benchmark
- [ ] Proactive alerts

## Architecture

```mermaid
flowchart LR
  UI["React UI (Vite + Tailwind)"] -->|"POST /chat/stream (NDJSON)"| API["FastAPI (backend/app/main.py)"]
  API --> AG["Agent loop (Budget + run_stream)"]
  AG -->|"stream=True, max_tokens=4096"| LLM["LLMProvider (NIM, Ollama, OpenAI-compatible)"]
  AG --> REG["ToolRegistry"]
  REG --> T1["get_stock_price"]
  REG --> T2["get_portfolio / get_portfolio_summary"]
  REG --> T3["calculate"]
  REG --> T4["report_gap"]
  AG --> LOG["FailureLogger (data/failures.jsonl)"]
```

Three base classes keep the backend extensible:

| Layer | Base class | Adding something new |
|---|---|---|
| Models | `LLMProvider` (`backend/app/llm/base.py`) | Subclass it, add one line in `backend/app/llm/factory.py` |
| Tools | `Tool` (`backend/app/tools/base.py`) | Subclass it, register it in `backend/app/tools/__init__.py` |
| Agent | `Agent` (`backend/app/agent/loop.py`) | Handles steps, budgets, caching, streaming, and logging |

## Design decisions

- **Hand-written agent loop** instead of an orchestration framework, so every step, token count, and error is explicit and debuggable.
- **OpenAI-style messages as the internal format**, compatible across NIM, Ollama, and OpenAI-compatible servers.
- **Tools never crash the agent.** Failures return a `ToolResult` with an explicit `failure_type`, while provider errors raise `LLMProviderError` with an HTTP `status_code` and `kind` (`timeout`, `auth`, `rate_limit`, `connection`, `http_<status>`, `truncated`, `empty_response`).
- **Bounded agent budget & per-request tool caching.** `Agent` enforces `max_steps=12`, `max_tokens=20_000`, and `max_seconds=45.0`, deduplicates repeated tool calls within a turn, and runs a final tool-free wrap-up if a budget limit is reached.
- **Internal LLM streaming & no timeout retries.** `OpenAICompatibleProvider` streams tokens internally (`stream=True`) with a `45s` wall-clock timeout and `max_tokens=4096`, does not retry `APITimeoutError` or `AuthenticationError`, and checks for empty truncated reasoning responses (`finish_reason == "length"` with empty content). The frontend waits `120s` (`AbortSignal.timeout(120_000)`) so backend errors reach the UI before the browser aborts.
- **Write actions blocked by default** (`requires_confirmation = True` on `Tool`).
- **Tool output is treated as data, never instructions**, as a defense against prompt injection.

## Lessons from testing

Real failures caught during development, reflected in prompt rules, tools, and `backend/tests/queries.json`:

| Query / Case | What went wrong | Fix |
|---|---|---|
| `"Is it down?"` with no context | Model guessed a stock instead of asking | Prompt rule to ask one short clarifying question, plus conversation history |
| `"What was my last purchase?"` | Answered from the portfolio file, which has no purchase history | `get_portfolio` description explicitly states it has no dates/spending; `report_gap` logs missing sources |
| `"How much did I spend on Zomato?"` | Substituted portfolio holdings for spending data | Prompt rule forbids substituting data sources for spending/purchase queries |
| `"Nifty.NS"` / `"NIFTY.NS"` & portfolio P&L | Ticker lookup failed on index names and required many sequential steps | `resolve_ticker` aliases (`^NSEI`, `^BSESN`) + concurrent `get_portfolio_summary` tool |
| 12-coin reasoning prompt on thinking model | `APITimeoutError` after hitting the old 20s non-streaming timeout + retry | Internal `stream=True`, 45s timeout (120s frontend), `max_tokens=4096`, no timeout retry, `llm_timeout`/`llm_truncated` error kinds |

## Evaluation

Test cases live in `backend/tests/queries.json` (currently 5 queries covering ambiguity, missing data/gap reporting, live stock lookup, and worst-case reasoning timeout/truncation behavior).

| Suite | Scope | Command |
|---|---|---|
| Offline unit suite | 24 unit/schema tests using `FakeProvider` & mocked SDK errors | `python -m pytest -v` |
| Live LLM eval | Runs `tests/queries.json` against the configured `.env` provider | `$env:RUN_LIVE_EVAL="1"; python -m pytest tests/test_queries.py -v` |

## Privacy and safety

- Read-only by default; no sending, deleting, or modifying external accounts.
- Card-like and long numeric sequences (9–19 digits) are masked to `[CARD]` / `[NUMBER]` in `backend/data/failures.jsonl`.
- On hosted providers (e.g., NVIDIA NIM), prompts leave your machine. For fully local use, set `LLM_PROVIDER=ollama` in `backend/.env`.
- Secrets live in `backend/.env`, which is gitignored.

## Setup (Windows)

### 1. Backend

```powershell
cd z-profiler\backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # set LLM_BASE_URL, LLM_API_KEY, LLM_MODEL (and optional LLM_PROVIDER)
python check_llm.py         # quick NIM connectivity check
python -m pytest -v         # offline unit tests
uvicorn app.main:app --reload
```

API endpoints on `http://localhost:8000`:
- `GET /health`
- `POST /chat` (JSON `ChatResponse`)
- `POST /chat/stream` (NDJSON events: `step`, `tool_call`, `tool_result`, `final`, `error`)

### 2. Frontend

```powershell
cd z-profiler\frontend
bun install
bun run dev
```

Open `http://localhost:5173`. Optional checks:

```powershell
bun run build
bun run lint
```

### Neon

FastAPI runs as a Python service. The Neon CLI reads [neon.ts](neon.ts) to manage Postgres, Auth, and the private `uploads` bucket.

1. From the root, link the intended Neon project and branch, then run `neon deploy`. The CLI writes `.env.local` or updates the existing root `.env`. Keep that file out of Git.
2. From `backend/`, install `requirements.txt` and run `python -m app.neon` to create the portfolio table using the direct Postgres connection. Start FastAPI with the command above.
3. Install the frontend dependencies with `bun install --frozen-lockfile` from `frontend/`. Run `npm run build` from the root or `bun run dev` from `frontend/`.
4. Sign in, choose **Import portfolio JSON**, and select an array of holdings. For example, `[{"ticker":"TCS.NS","quantity":2,"buy_price":1234.5}]`. Chat reads the signed-in user's active import from the private bucket using the reference in Postgres.

For a hosted frontend, register its exact origin in Neon Auth and set `APP_ORIGINS` on the backend to the allowed origins separated by spaces. Set `VITE_API_URL` at build time to the FastAPI URL. For separate deployment directories, pass each Neon variable to the Python process and pass `NEON_AUTH_BASE_URL` to the frontend build. Only the public Auth URL is included in the frontend bundle.

## Known limitations

- Free hosted models can vary in latency or hit rate limits; thinking models spend completion tokens on `reasoning_content` before emitting final text.
- Pure heavy reasoning prompts without tools can still hit the `45s` / `4096`-token ceiling and return a clean `llm_timeout` or `llm_truncated` error.
- Local development without Neon reads `backend/data/portfolio.json`. With Neon, users import their own portfolios. Each changed import stores a private version and updates the active reference.

## Roadmap

1. Gmail search integration (read-only)
2. Bank / UPI statement ingestion (CSV)
3. Larger evaluation set (`queries.json`) and cross-model comparison table
4. Multi-agent workflow and proactive spending/portfolio alerts
5. Demo recording
