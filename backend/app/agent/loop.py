import inspect
import json
import logging
import time
from collections.abc import Generator, Iterator
from dataclasses import asdict, dataclass, field
from typing import Any

from app.agent.logger import FailureLogger
from app.llm.base import LLMProvider, LLMProviderError, LLMResponse
from app.tools.base import ToolResult
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


@dataclass
class Budget:
    max_steps: int = 12  # backstop only
    max_tokens: int = 20_000
    max_seconds: float = 45.0
    steps: int = 0
    tokens: int = 0
    started: float = field(default_factory=lambda: time.monotonic())

    def exhausted(self) -> str | None:
        if self.steps >= self.max_steps:
            return "steps"
        if self.tokens >= self.max_tokens:
            return "tokens"
        if time.monotonic() - self.started >= self.max_seconds:
            return "time"
        return None


@dataclass
class AgentResult:
    answer: str
    evidence: list[dict]
    steps: int


class Agent:
    def __init__(
        self,
        provider: LLMProvider,
        registry: ToolRegistry,
        system_prompt: str,
        logger: FailureLogger | None = None,
        max_steps: int = 12,
        max_tokens: int = 20_000,
        max_seconds: float = 45.0,
    ):
        self.provider = provider
        self.registry = registry
        self.system_prompt = system_prompt
        self.logger = logger
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.max_seconds = max_seconds

    def _supports_tool_choice(self) -> bool:
        params = inspect.signature(self.provider.chat).parameters.values()
        return any(
            p.name == "tool_choice" or p.kind == inspect.Parameter.VAR_KEYWORD
            for p in params
        )

    def _log_provider_error(
        self,
        question: str,
        step: int,
        exc: Exception,
        *,
        wrapup: bool = False,
    ) -> None:
        failure_type = (
            f"llm_{exc.kind}" if isinstance(exc, LLMProviderError) else "llm_error"
        )
        details: dict[str, Any] = {"step": step, "error": str(exc)}
        if wrapup:
            details["wrapup"] = True
        if isinstance(exc, LLMProviderError):
            details["status_code"] = exc.status_code
        if self.logger:
            self.logger.log(question, failure_type, details)

    def _chat(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        *,
        tool_choice: str | None = None,
        emit_deltas: bool,
    ) -> Generator[dict[str, Any], None, LLMResponse]:
        if not emit_deltas:
            if tool_choice is None:
                return self.provider.chat(messages, tools)
            return self.provider.chat(messages, tools, tool_choice=tool_choice)

        for part in self.provider.stream_chat(messages, tools, tool_choice=tool_choice):
            if isinstance(part, LLMResponse):
                return part
            yield {"type": "delta", "text": part}
        raise RuntimeError("Model stream ended without a response")

    def run_stream(
        self,
        question: str,
        history: list[dict] | None = None,
        *,
        emit_deltas: bool = True,
    ) -> Iterator[dict[str, Any]]:
        """Run the agent loop, yielding progress, text chunks, and a final answer."""
        messages = [
            {"role": "system", "content": self.system_prompt},
            *(history or []),
            {"role": "user", "content": question},
        ]
        evidence: list[dict] = []
        seen: dict[tuple[str, str], ToolResult] = {}
        budget = Budget(
            max_steps=self.max_steps,
            max_tokens=self.max_tokens,
            max_seconds=self.max_seconds,
        )

        exhausted_reason: str | None = None
        while True:
            exhausted_reason = budget.exhausted()
            if exhausted_reason is not None:
                break

            budget.steps += 1
            step = budget.steps
            logger.info("Agent step %d/%d", step, budget.max_steps)
            yield {
                "type": "step",
                "step": step,
                "max_steps": budget.max_steps,
                "message": f"Agent step {step}/{budget.max_steps}",
            }
            try:
                resp = yield from self._chat(
                    messages, self.registry.schemas(), emit_deltas=emit_deltas
                )
            except Exception as e:
                logger.error("Provider error on step %d: %s", step, e)
                self._log_provider_error(question, step, e)
                raise

            budget.tokens += getattr(resp, "usage_tokens", 0) or 0

            if not resp.tool_calls:
                yield {
                    "type": "final",
                    "answer": resp.text or "",
                    "evidence": evidence,
                    "steps": budget.steps,
                }
                return

            messages.append(resp.assistant_message)
            for call in resp.tool_calls:
                visible_arguments = self.registry.visible_arguments(call.name, call.arguments)
                logger.info("Calling tool %s(%s)", call.name, visible_arguments)
                yield {
                    "type": "tool_call",
                    "step": step,
                    "call_id": call.id,
                    "tool": call.name,
                    "arguments": visible_arguments,
                    "message": f"Calling tool {call.name}",
                }
                if call.parse_error:
                    result = ToolResult.fail(call.parse_error, "tool_error")
                    cached = False
                else:
                    key = (call.name, json.dumps(call.arguments, sort_keys=True))
                    if key in seen:
                        logger.info(
                            "Using cached result for %s(%s)", call.name, visible_arguments
                        )
                        result = seen[key]
                        cached = True
                    else:
                        result = self.registry.execute(call.name, call.arguments)
                        if self.registry.caches_result(call.name):
                            seen[key] = result
                        cached = False

                if not cached and call.name == "report_gap" and self.logger:
                    self.logger.log(question, "reported_gap", call.arguments)

                if not cached and not result.ok and self.logger:
                    self.logger.log(
                        question,
                        result.failure_type or "tool_error",
                        {"tool": call.name, "error": result.error},
                    )
                result_dict = asdict(result)
                evidence.append(
                    {
                        "tool": call.name,
                        "arguments": visible_arguments,
                        "result": result_dict,
                    }
                )
                yield {
                    "type": "tool_result",
                    "step": step,
                    "call_id": call.id,
                    "tool": call.name,
                    "arguments": visible_arguments,
                    "result": result_dict,
                }
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": result.to_message(),
                    }
                )

        logger.info(
            "Budget exhausted (%s) after %d steps, %d tokens; running wrap-up",
            exhausted_reason,
            budget.steps,
            budget.tokens,
        )
        yield {
            "type": "step",
            "step": budget.steps,
            "max_steps": budget.max_steps,
            "message": f"Budget reached ({exhausted_reason}) — summarizing results",
        }
        messages.append(
            {
                "role": "user",
                "content": (
                    "Your tool budget is used up. Do not call any more tools. "
                    "Answer using only the results above, and state clearly "
                    "what you could not find."
                ),
            }
        )
        try:
            tool_choice = "none" if self._supports_tool_choice() else None
            resp = yield from self._chat(
                messages,
                self.registry.schemas() if tool_choice else None,
                tool_choice=tool_choice,
                emit_deltas=emit_deltas,
            )
        except Exception as e:
            logger.error("Provider error during wrap-up: %s", e)
            self._log_provider_error(question, budget.steps, e, wrapup=True)
            raise

        budget.tokens += getattr(resp, "usage_tokens", 0) or 0
        if self.logger:
            self.logger.log(
                question,
                "budget_exhausted",
                {
                    "reason": exhausted_reason,
                    "steps": budget.steps,
                    "tokens": budget.tokens,
                },
            )
        yield {
            "type": "final",
            "answer": resp.text or "I ran out of budget.",
            "evidence": evidence,
            "steps": budget.steps,
        }

    def run(self, question: str, history: list[dict] | None = None) -> AgentResult:
        """Run the agent loop to completion and return the final AgentResult."""
        final_event: dict[str, Any] | None = None
        for event in self.run_stream(question, history=history, emit_deltas=False):
            if event["type"] == "final":
                final_event = event
        if final_event is None:
            raise RuntimeError("Agent stream ended without a final event")
        return AgentResult(
            answer=final_event["answer"],
            evidence=final_event["evidence"],
            steps=final_event["steps"],
        )
