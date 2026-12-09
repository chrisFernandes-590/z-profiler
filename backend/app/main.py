import json
import logging
import os
from functools import cache
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints

from app.agent.logger import FailureLogger
from app.agent.loop import Agent
from app.agent.prompt import SYSTEM_PROMPT
from app.llm.base import LLMProviderError
from app.llm.factory import get_provider
from app.neon import NeonServices, Portfolio, PORTFOLIO_SOURCE
from app.tools import build_default_registry

if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

logger = logging.getLogger(__name__)

app = FastAPI()
neon = NeonServices.from_env()
provider = get_provider()
failure_logger = FailureLogger()
agent = Agent(provider, build_default_registry(), SYSTEM_PROMPT, failure_logger)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("APP_ORIGINS", "http://localhost:5173").split(),
    allow_methods=["*"],
    allow_headers=["*"],
)

bearer = HTTPBearer(auto_error=False)


def current_user(
    authorization: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str | None:
    return neon.user_id(authorization) if neon else None


def chat_agent(user_id: Annotated[str | None, Depends(current_user)]) -> Agent:
    if neon is None or user_id is None:
        return agent
    services = neon

    @cache
    def load_holdings() -> list[dict] | None:
        portfolio = services.read_portfolio(user_id)
        return portfolio.model_dump() if portfolio is not None else None

    registry = build_default_registry(load_holdings, PORTFOLIO_SOURCE)
    return Agent(provider, registry, SYSTEM_PROMPT, failure_logger)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    history: list[ChatMessage] = Field(default_factory=list, max_length=10)


class ToolResultOut(BaseModel):
    ok: bool
    data: Any = None
    source: str = ""
    error: str | None = None
    failure_type: str | None = None


class EvidenceOut(BaseModel):
    tool: str
    arguments: dict[str, Any]
    result: ToolResultOut


class ChatResponse(BaseModel):
    answer: str
    evidence: list[EvidenceOut]
    steps: int


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/portfolio")
def get_portfolio(response: Response, user_id: Annotated[str | None, Depends(current_user)]):
    if neon is None or user_id is None:
        raise HTTPException(404, "Cloud portfolio is unavailable.")
    response.headers["Cache-Control"] = "no-store"
    return neon.read_portfolio(user_id)


@app.put("/portfolio", status_code=204)
def put_portfolio(portfolio: Portfolio, user_id: Annotated[str | None, Depends(current_user)]):
    if neon is None or user_id is None:
        raise HTTPException(404, "Cloud portfolio is unavailable.")
    neon.save_portfolio(user_id, portfolio)


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, request_agent: Annotated[Agent | None, Depends(chat_agent)] = None):
    logger.info("POST /chat question=%r history_len=%d", req.question, len(req.history))
    history = [m.model_dump() for m in req.history] or None
    try:
        result = (request_agent or agent).run(req.question, history=history)
    except LLMProviderError as e:
        logger.error("Chat failed due to LLM provider error: %s", e)
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    except Exception as e:
        logger.exception("Unhandled error in /chat")
        raise HTTPException(status_code=500, detail=f"Internal error: {e}") from e
    return {"answer": result.answer, "evidence": result.evidence, "steps": result.steps}


@app.post("/chat/stream")
def chat_stream(req: ChatRequest, request_agent: Annotated[Agent | None, Depends(chat_agent)] = None):
    logger.info(
        "POST /chat/stream question=%r history_len=%d", req.question, len(req.history)
    )
    history = [m.model_dump() for m in req.history] or None

    def event_stream():
        try:
            for event in (request_agent or agent).run_stream(req.question, history=history):
                yield json.dumps(event, default=str) + "\n"
        except LLMProviderError as e:
            logger.error("Chat stream failed due to LLM provider error: %s", e)
            yield json.dumps(
                {"type": "error", "detail": str(e), "status_code": e.status_code}
            ) + "\n"
        except Exception as e:
            logger.exception("Unhandled error in /chat/stream")
            yield json.dumps(
                {"type": "error", "detail": f"Internal error: {e}", "status_code": 500}
            ) + "\n"

    return StreamingResponse(
        event_stream(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
