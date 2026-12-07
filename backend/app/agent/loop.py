import logging
from dataclasses import asdict, dataclass

from app.agent.logger import FailureLogger
from app.llm.base import LLMProvider
from app.tools.base import ToolResult
from app.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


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
        max_steps: int = 6,
    ):
        self.provider = provider
        self.registry = registry
        self.system_prompt = system_prompt
        self.logger = logger
        self.max_steps = max_steps

    def run(self, question: str, history: list[dict] | None = None) -> AgentResult:
        messages = [
            {"role": "system", "content": self.system_prompt},
            *(history or []),
            {"role": "user", "content": question},
        ]
        evidence: list[dict] = []

        for step in range(1, self.max_steps + 1):
            logger.info("Agent step %d/%d", step, self.max_steps)
            try:
                resp = self.provider.chat(messages, self.registry.schemas())
            except Exception as e:
                logger.error("Provider error on step %d: %s", step, e)
                if self.logger:
                    self.logger.log(
                        question, "llm_error", {"step": step, "error": str(e)}
                    )
                raise
            if not resp.tool_calls:
                return AgentResult(resp.text or "", evidence, step)

            messages.append(resp.assistant_message)
            for call in resp.tool_calls:
                logger.info("Calling tool %s(%s)", call.name, call.arguments)
                if call.parse_error:
                    result = ToolResult.fail(call.parse_error, "tool_error")
                else:
                    result = self.registry.execute(call.name, call.arguments)

                if call.name == "report_gap" and self.logger:
                    self.logger.log(question, "reported_gap", call.arguments)

                if not result.ok and self.logger:
                    self.logger.log(
                        question,
                        result.failure_type or "tool_error",
                        {"tool": call.name, "error": result.error},
                    )
                evidence.append(
                    {
                        "tool": call.name,
                        "arguments": call.arguments,
                        "result": asdict(result),
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": result.to_message(),
                    }
                )

        if self.logger:
            self.logger.log(question, "max_steps_reached", {"steps": self.max_steps})
        return AgentResult(
            "I couldn't finish this within the step limit.",
            evidence,
            self.max_steps,
        )
