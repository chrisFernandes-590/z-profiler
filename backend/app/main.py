import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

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


class ChatRequest(BaseModel):
    question: str


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/chat")
def chat(req: ChatRequest):
    logger.info("POST /chat question=%r", req.question)
    try:
        result = agent.run(req.question)
    except LLMProviderError as e:
        logger.error("Chat failed due to LLM provider error: %s", e)
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    except Exception as e:
        logger.exception("Unhandled error in /chat")
        raise HTTPException(status_code=500, detail=f"Internal error: {e}") from e
    return {"answer": result.answer, "evidence": result.evidence, "steps": result.steps}
