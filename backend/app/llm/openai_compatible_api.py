from __future__ import annotations

import json
import logging
import time

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

from .base import LLMProvider, LLMProviderError, LLMResponse, ToolCall

logger = logging.getLogger(__name__)


class OpenAICompatibleProvider(LLMProvider):
    """Works with any server that speaks the OpenAI chat format."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        temperature: float = 0.2,
        max_retries: int = 1,
        timeout: float = 20.0,
    ):
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if timeout <= 0:
            raise ValueError("timeout must be > 0")
        # Disable OpenAI SDK's hidden retries (default 2) and 600s timeout so
        # failures surface quickly and are logged in one place.
        self.client = OpenAI(
            base_url=base_url, api_key=api_key, timeout=timeout, max_retries=0
        )
        self.model = model
        self.temperature = temperature
        self.max_retries = max_retries
        self.timeout = timeout

    def chat(self, messages, tools=None) -> LLMResponse:
        kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if tools:
            kwargs["tools"] = tools

        if self.max_retries < 0:
            raise ValueError("max_retries must be >= 0")

        for attempt in range(self.max_retries + 1):
            try:
                resp = self.client.chat.completions.create(**kwargs)
                break
            except (
                RateLimitError,
                APITimeoutError,
                APIConnectionError,
                InternalServerError,
            ) as e:
                if attempt == self.max_retries:
                    logger.error(
                        "LLM call failed after %d attempt(s) (model=%s): %s",
                        attempt + 1,
                        self.model,
                        e,
                    )
                    raise LLMProviderError(
                        f"LLM request failed ({type(e).__name__}): {e}",
                        status_code=_status_for_error(e),
                    ) from e
                delay = min(2 * 2**attempt, 4)
                logger.warning(
                    "LLM transient error on attempt %d/%d (model=%s): %s; retrying in %ds",
                    attempt + 1,
                    self.max_retries + 1,
                    self.model,
                    e,
                    delay,
                )
                time.sleep(delay)
            except APIError as e:
                logger.error("LLM API error (model=%s): %s", self.model, e)
                raise LLMProviderError(
                    f"LLM API error ({type(e).__name__}): {e}",
                    status_code=_status_for_error(e),
                ) from e

        if not resp.choices:
            raise LLMProviderError(
                f"LLM returned no choices (model={self.model})", status_code=502
            )

        msg = resp.choices[0].message
        calls: list[ToolCall] = []
        for tc in msg.tool_calls or []:
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
                err = (
                    None
                    if isinstance(args, dict)
                    else "Arguments must be a JSON object"
                )
                args = args if isinstance(args, dict) else {}
            except json.JSONDecodeError as e:
                args, err = {}, f"Invalid JSON arguments: {e}"
            calls.append(ToolCall(tc.id, tc.function.name, args, err))

        assistant_message = {"role": "assistant", "content": msg.content}
        if msg.tool_calls:
            assistant_message["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments or "{}",
                    },
                }
                for tc in msg.tool_calls
            ]
        return LLMResponse(
            text=msg.content,
            tool_calls=calls,
            assistant_message=assistant_message,
            finish_reason=resp.choices[0].finish_reason,
        )


def _status_for_error(exc: Exception) -> int:
    if isinstance(exc, APITimeoutError):
        return 504
    if isinstance(exc, RateLimitError):
        return 429
    if isinstance(exc, APIStatusError) and exc.status_code in (502, 503, 504):
        return exc.status_code
    return 502
