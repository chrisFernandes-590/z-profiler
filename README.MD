# Z-Profiler

A privacy-first, read-only AI agent with a single search bar. Ask about your stocks, spending, email and documents in plain language. The agent decides at question time which tools to call, and every answer shows its source.

> **Status:** early development (backend working, UI in progress). Not financial advice.

<!-- Add a screenshot or a short GIF here as soon as the React UI exists. A visual at the top matters more than any text. -->

## Why this project

Most "chat with your data" demos hard-code features and let the model guess numbers. This project takes a different approach:

- **Nothing is predefined.** There is no stock tab or purchases tab. The model picks tools per question.
- **Numbers come from tools, never from the model's memory.** All arithmetic goes through a calculator tool.
- **Every answer shows evidence:** which tool ran, with what input, and where the data came from.
- **Model-agnostic.** Switch between NVIDIA NIM, a local Ollama model, or any OpenAI-compatible API by editing `.env`.
- **It tracks its own failures.** When it can't answer, it logs why, so the next thing to build comes from real usage.

## Progress

- [x] Class-based backend: `LLMProvider`, `Tool`, `ToolRegistry`, `Agent`
- [x] Providers: NVIDIA NIM, Ollama, generic OpenAI-compatible
- [x] Tools: stock price (yfinance), portfolio (local JSON), safe calculator
- [x] Failure log with PII masking (`data/failures.jsonl`)
- [x] Offline tests using a fake model provider
- [ ] Conversation history (`/chat` is currently stateless)
- [ ] `report_gap` tool so refusals are logged
- [ ] React UI with evidence panel
- [ ] Gmail search (read-only)
- [ ] Bank / UPI statement tool (CSV)
- [ ] Evaluation set and model comparison
- [ ] Short demo video

## Architecture

```mermaid
flowchart LR
  UI["React search bar"] --> API["FastAPI /chat"]
  API --> AG["Agent loop"]
  AG --> LLM["LLMProvider (NIM, Ollama, any OpenAI-compatible)"]
  AG --> REG["Tool registry"]
  REG --> T1["Stock prices"]
  REG --> T2["Portfolio"]
  REG --> T3["Calculator"]
  AG --> LOG["Failure log"]
```

Three base classes keep it extensible:

| Layer | Base class | Adding something new |
|---|---|---|
| Models | `LLMProvider` | Subclass it, add one line in `llm/factory.py` |
| Tools | `Tool` | Subclass it, add one line in `tools/__init__.py` |
| Agent | `Agent` | Never changes |

## Design decisions

- **Hand-written agent loop** (about 100 lines) instead of a framework, so every step is visible and debuggable.
- **OpenAI-style messages as the internal format**, since most providers support it.
- **Tools never crash the agent.** Errors come back as a `ToolResult` with a failure type.
- **Write actions need confirmation** (`requires_confirmation = True`) and are blocked by default.
- **Tool output is treated as data, never instructions**, as a defense against prompt injection.

## Lessons from testing

Real failures found so far, each now a permanent test case:

| Query | What went wrong | Fix |
|---|---|---|
| "Is it down?" with no context | Model guessed a stock instead of asking | Prompt rule to ask when vague, plus conversation history |
| "What was my last purchase?" | Answered from the portfolio file, which has no purchase data | Tool descriptions now state what they do *not* contain |
| "How much did I spend on Zomato?" | Searched the wrong data source | Prompt rule: never substitute a different source |

## Evaluation

> Fill this in once the test set exists. Even a small table is more convincing than claims.

| Model | Tool-call accuracy | Correct refusals | Avg. latency |
|---|---|---|---|
| TBD | TBD | TBD | TBD |

Test set: `backend/tests/queries.json` (target: 50 queries covering lookups, math, missing data, ambiguity and refusals).

## Privacy and safety

- Read-only by default; no sending, deleting or moving anything.
- Card and account numbers are masked before logging.
- On a hosted model, your prompts leave your machine. For fully local use, set `LLM_PROVIDER=ollama`.
- Secrets live in `.env`, which is gitignored.

## Setup (Windows)

```powershell
git clone <your-repo-url>
cd ask-my-life\backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # then add your API key
python -m pytest            # tests run offline
uvicorn app.main:app --reload
```

Open `http://localhost:8000/docs` and try `POST /chat`.

## Known limitations

- Free hosted models are rate-limited, and some handle tool calling poorly.
- Each question takes several model round trips, so answers can take around 10 seconds.
- No real email or bank data yet.

## Roadmap

1. Conversation memory and `report_gap`
2. React UI with evidence panel
3. Gmail, then bank statements
4. Multi-agent workflow
5. Evaluation across several models
6. Proactive alerts ("your electricity bill is 30% higher")
