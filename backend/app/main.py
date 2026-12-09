import json
import logging
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints

from app.agent.logger import FailureLogger
from app.agent.loop import Agent
from app.agent.prompt import SYSTEM_PROMPT
from app.llm.base import LLMProviderError
from app.llm.factory import get_provider
from app.tools import build_default_registry

if not logging.getLogger().handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

logger = logging.getLogger(__name__)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

agent = Agent(get_provider(), build_default_registry(), SYSTEM_PROMPT, FailureLogger())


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


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    logger.info("POST /chat question=%r history_len=%d", req.question, len(req.history))
    history = [m.model_dump() for m in req.history] or None
    try:
        result = agent.run(req.question, history=history)
    except LLMProviderError as e:
        logger.error("Chat failed due to LLM provider error: %s", e)
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    except Exception as e:
        logger.exception("Unhandled error in /chat")
        raise HTTPException(status_code=500, detail=f"Internal error: {e}") from e
    return {"answer": result.answer, "evidence": result.evidence, "steps": result.steps}


@app.post("/chat/stream")
def chat_stream(req: ChatRequest):
    logger.info(
        "POST /chat/stream question=%r history_len=%d", req.question, len(req.history)
    )
    history = [m.model_dump() for m in req.history] or None

    def event_stream():
        try:
            for event in agent.run_stream(req.question, history=history):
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
