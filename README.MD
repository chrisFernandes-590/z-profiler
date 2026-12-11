# Z-Profiler

A privacy-first personal data assistant with a single chat interface. Ask about stocks, portfolio P&L, spending, or attached files in plain language. The agent streams its progress, grounds numbers in tool output, and can create downloadable files.

> **Status:** working FastAPI streaming backend and React UI (`frontend/`) with chat file attachments and agent-generated artifacts.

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
- [x] Signed-in chat history, rolling summaries, and explicit cross-chat memories on `/chat` and `/chat/stream` (up to 10 browser-supplied messages in local mode)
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
  API --> FILES["Artifact service"]
  REG --> FILES
  FILES --> PG["Neon Postgres file metadata and chat links"]
  FILES --> S3["Private Neon Object Storage"]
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

- Agent-generated files are saved inside the app. The agent has read-only access to external data sources.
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
2. From `backend/`, install `requirements.txt` and run `python -m app.neon` to create the portfolio, file, and chat-artifact tables using the direct Postgres connection. Start FastAPI with the command above.
3. Install the frontend dependencies with `bun install --frozen-lockfile` from `frontend/`. Run `npm run build` from the root or `bun run dev` from `frontend/`.
4. Sign in and choose **Import portfolio**. Select a Zerodha Kite holdings CSV with `Instrument`, `Qty.`, and `Avg. cost` columns, or a JSON array such as `[{"ticker":"TCS.NS","quantity":2,"buy_price":1234.5}]`. The file limit is 256 KiB and 500 holdings. Chat reads the signed-in user's active import from the private bucket using the reference in Postgres.

For a Zerodha CSV without exchange suffixes, the importer maps stock symbols to NSE and numeric security codes to BSE. It preserves an existing `.NS` or `.BO` suffix.

For a hosted frontend, register its exact origin in Neon Auth and set `APP_ORIGINS` on the backend to the allowed origins separated by spaces. Set `VITE_API_URL` at build time to the FastAPI URL. For separate deployment directories, pass each Neon variable to the Python process and pass `NEON_AUTH_BASE_URL` to the frontend build. Only the public Auth URL is included in the frontend bundle.

### Chat history and memory

For an existing Neon installation, run `python -m app.neon` from `backend/` on your development branch before starting the updated app. It creates the chat history and memory tables.

- **History** reopens signed-in chats and lets you load earlier messages. The active chat also reopens on refresh in the same browser tab. The transcript stores completed questions and answers. Previous sessions that existed only in browser state have no saved transcript.
- **Short-term memory** uses recent turns and a rolling summary for the current chat. Once eight turns accumulate beyond the summary, the configured text model summarizes the oldest four after the reply. If summarization keeps failing, older turns can temporarily fall outside the prompt window while remaining available in History.
- **Long-term memory** saves explicit requests such as `/remember I prefer INR in portfolio summaries` or `Remember that I prefer INR in portfolio summaries`. Relevant saved entries are available in other chats for the same user. Open **Memory** to edit or forget an entry and view its original chat. Forgetting removes the saved entry from future cross-chat recall. Its original message stays in History.

On hosted models, recent chat text, summaries, and relevant saved memories may be sent to the configured model provider. Local chats without Neon still use browser session context.

### Web search

English Wikipedia search works without a key. For broader results, set `TAVILY_API_KEY` in `backend/.env` or your backend host's environment, then restart FastAPI. Tavily's free plan includes 1,000 monthly credits, and a basic search uses one credit. If you already use Brave, `BRAVE_SEARCH_API_KEY` continues to work when no Tavily key is configured. The selected provider receives public search terms. Open **Thinking** to see the query and follow result links.

If you use Neon chat history, run `python -m app.neon` from `backend/` to restore web citations and downloadable files when reopening newly saved replies.

### Chat files

The chat attachment button accepts files of any format up to 10 MiB each. Send a message to link the selected files to the chat. The **Files** panel lists saved files for download across sessions. When asked, the agent can create downloadable text, Markdown, CSV, and JSON files up to 64 KiB.

- Neon Object Storage keeps the original bytes in the private bucket. Postgres stores each file's owner, name, media type, byte count, checksum, object key, timestamp, and origin.
- Uploads with the same SHA-256 checksum within an account reuse a saved file and its index, including its saved filename. Sending the attachment links that file to the current chat. Existing copies keep their original chat links.
- Use **Attach** in the Files panel to add a saved file to your next message without uploading it again.
- `z_profiler_chat_artifacts` links files to chat IDs. `POST /chat/stream` links the message's selected attachments and emits an artifact event when the agent saves a file. Chat messages are currently held by the frontend.
- `POST /files` accepts one multipart field named `file`. `GET /files` lists files for the signed-in user and can filter by `chat_id`. `GET /files/{id}` returns metadata, and `GET /files/{id}/content` downloads the original bytes. Downloads check ownership and are served as attachments.
- Use **Delete** in the Files panel to remove a saved file from every chat it was attached to. `DELETE /files/{id}` removes its search passages and embeddings and deletes the original from object storage. The backend retries storage cleanup if a temporary error interrupts it.
- The agent can look up files in the current chat and inspect bounded previews of text, CSV, TSV, JSON, and XLSX. PDFs and other binary formats can be downloaded through the Files panel.

### Document Q&A

With document search enabled, attach a PDF, DOCX, UTF-8 TXT, or Markdown file to a chat. The file shows **Indexing** while the backend prepares it. Ask a question once it shows **Ready** or **Partially indexed**. Click a citation in the answer to read the excerpt and download the original. An existing upload is queued when first used in a chat.

```mermaid
flowchart LR
  UI["React chat"] -->|"Upload and status"| API["FastAPI"]
  API -->|"Save original"| FILES["Private Neon Object Storage"]
  API -->|"Queue indexing"| DB["Neon Postgres and pgvector"]
  DB -->|"Claim job"| WORKER["Indexing worker"]
  FILES -->|"Read document"| WORKER
  WORKER -->|"Extract text or run OCR"| MODEL["MiniLM embeddings"]
  MODEL -->|"Write passages and source locations"| DB
  UI -->|"Ask a question"| CHAT["Existing chat agent"]
  CHAT -->|"Search this user's chat files"| SEARCH["Document search tool"]
  SEARCH -->|"Embed the question"| MODEL
  SEARCH <-->|"Meaning and keyword search"| DB
  SEARCH -->|"Return matching passages"| CHAT
  CHAT <-->|"Generate answer using selected excerpts"| LLM["Configured chat model"]
  CHAT -->|"Return answer and citations"| UI
```

The worker uses English OCR for up to 10 scanned pages or inline images per file. PDF citations use page numbers, Word citations use paragraph or table references, and text citations use line ranges. Files with some unreadable pages can still be partially indexed. Spreadsheets continue to use the existing file preview tools. OCR and embeddings run on the backend, and the configured chat model receives the excerpts selected for the answer.

Set `VISION_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b` to enable image questions through NVIDIA's free prototype endpoint. The backend sends the selected PNG, JPEG, or WebP images and the question to NVIDIA for that turn. Attach up to four images per message. If the text model uses a different provider, set a separate NVIDIA key in `VISION_API_KEY`.

#### Enable document search locally

1. Use a Neon development branch. From `backend/`, install `requirements.txt` and ensure Tesseract with English language data is on `PATH`, or set `RAG_TESSERACT_EXECUTABLE` to its executable path.
2. From `backend/`, run `python -m app.rag.setup_model` to download the pinned MiniLM files. Set `RAG_MODEL_DIR` to use a different model directory.
3. Set `RAG_ENABLED=1` in the environment for both `python -m app.neon` and the FastAPI process. Run the schema command with `DATABASE_URL_UNPOOLED` before starting the app. The application uses the existing pooled `DATABASE_URL`.

#### Free hosted demo

The [Render Blueprint](render.yaml) defines a static React site and a free Docker service for FastAPI. The image includes English OCR and the embedding model. Run the schema command against the intended Neon development branch before connecting Render to it. In Render, supply the API service's Neon and Groq credentials and use the static site's HTTPS origin as `APP_ORIGINS`. For the static site, set `NEON_AUTH_BASE_URL` and set `VITE_API_URL` to the API service's HTTPS URL. Add the site's origin to Neon Auth trusted domains.

Free plans have usage limits and the API sleeps when idle. Indexing resumes after the API wakes. Smoke test a scanned PDF on the free instance to check indexing time and memory while using chat. Keep Render, Neon, and Groq on their free plans. Without a Render payment method, the service suspends at its limits instead of charging for overages.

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
