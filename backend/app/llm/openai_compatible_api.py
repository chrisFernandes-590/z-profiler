from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator
from typing import Any

import httpx2
from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

from app.rate_limiter.algorithms.token_bucket import TokenBucket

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
        timeout: float = 45.0,
        max_tokens: int | None = 4096,
        stream: bool = True,
        rate_limiter: TokenBucket | None = None,
    ):
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if timeout <= 0:
            raise ValueError("timeout must be > 0")
        if max_tokens is not None and max_tokens <= 0:
            raise ValueError("max_tokens must be > 0")
        # Disable OpenAI SDK's hidden retries (default 2) and 600s timeout so
        # failures surface quickly and are logged in one place.
        self.client = OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=httpx2.Timeout(timeout, connect=min(10.0, timeout)),
            max_retries=0,
        )
        self.model = model
        self.temperature = temperature
        self.max_retries = max_retries
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.stream = stream
        self._rate_limiter = rate_limiter

    def chat(self, messages, tools=None, *, tool_choice=None) -> LLMResponse:
        response = next(
            self._request(messages, tools, tool_choice=tool_choice, emit_deltas=False)
        )
        assert isinstance(response, LLMResponse)
        return response

    def stream_chat(
        self, messages, tools=None, *, tool_choice=None
    ) -> Iterator[str | LLMResponse]:
        return self._request(messages, tools, tool_choice=tool_choice, emit_deltas=True)

    def _request(
        self, messages, tools, *, tool_choice, emit_deltas: bool
    ) -> Iterator[str | LLMResponse]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if self.max_tokens is not None:
            kwargs["max_tokens"] = self.max_tokens
        if tools:
            kwargs["tools"] = tools
            if tool_choice is not None:
                kwargs["tool_choice"] = tool_choice

        sent_text = False
        for attempt in range(self.max_retries + 1):
            if self._rate_limiter is not None:
                self._rate_limiter.acquire()
            try:
                if self.stream:
                    for part in self._chat_stream(kwargs, emit_deltas=emit_deltas):
                        if isinstance(part, str):
                            sent_text = True
                        yield part
                else:
                    yield self._chat_sync(kwargs)
                return
            except APITimeoutError as e:
                logger.error("LLM request timed out (model=%s)", self.model)
                raise LLMProviderError(
                    "The model took too long to respond.",
                    status_code=504,
                    kind="timeout",
                ) from e
            except AuthenticationError as e:
                logger.error("LLM authentication failed (model=%s)", self.model)
                raise LLMProviderError(
                    "The API key was rejected.",
                    status_code=401,
                    kind="auth",
                ) from e
            except (RateLimitError, InternalServerError, APIConnectionError) as e:
                # Restarting after text was sent would repeat or change the answer.
                if sent_text or attempt == self.max_retries:
                    logger.error(
                        "LLM call failed after %d attempt(s) (model=%s): %s",
                        attempt + 1,
                        self.model,
                        type(e).__name__,
                    )
                    raise _translate_error(e) from e
                delay = min(2 * 2**attempt, 4)
                logger.warning(
                    "LLM transient error on attempt %d/%d (model=%s): %s; retrying in %ds",
                    attempt + 1,
                    self.max_retries + 1,
                    self.model,
                    type(e).__name__,
                    delay,
                )
                time.sleep(delay)
            except APIStatusError as e:
                logger.error("LLM API status error (model=%s): %d", self.model, e.status_code)
                raise _translate_error(e) from e
            except APIError as e:
                logger.error("LLM API error (model=%s): %s", self.model, type(e).__name__)
                raise LLMProviderError(
                    f"Model API error ({type(e).__name__}).",
                    status_code=502,
                    kind="api_error",
                ) from e

        raise AssertionError("unreachable")

    def _chat_sync(self, kwargs: dict[str, Any]) -> LLMResponse:
        resp = self.client.chat.completions.create(**kwargs)
        if not getattr(resp, "choices", None):
            raise LLMProviderError(
                f"LLM returned no choices (model={self.model})",
                status_code=502,
                kind="empty_response",
            )
        choice = resp.choices[0]
        msg = choice.message
        raw_calls = [
            (tc.id, tc.function.name, tc.function.arguments or "{}")
            for tc in (msg.tool_calls or [])
        ]
        usage_tokens = int(getattr(getattr(resp, "usage", None), "total_tokens", 0) or 0)
        return _build_llm_response(
            text=msg.content,
            raw_calls=raw_calls,
            finish_reason=choice.finish_reason,
            usage_tokens=usage_tokens,
            model=self.model,
        )

    def _chat_stream(
        self, kwargs: dict[str, Any], *, emit_deltas: bool
    ) -> Iterator[str | LLMResponse]:
        stream_kwargs = {
            **kwargs,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        started = time.monotonic()
        stream = self.client.chat.completions.create(**stream_kwargs)

        text_parts: list[str] = []
        tool_acc: dict[int, dict[str, str]] = {}
        finish_reason: str | None = None
        usage_tokens = 0
        saw_choice = False

        try:
            for chunk in stream:
                if time.monotonic() - started > self.timeout:
                    raise LLMProviderError(
                        "The model took too long to respond.",
                        status_code=504,
                        kind="timeout",
                    )
                usage = getattr(chunk, "usage", None)
                if usage is not None:
                    usage_tokens = int(getattr(usage, "total_tokens", 0) or 0)
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                saw_choice = True
                choice = choices[0]
                if choice.finish_reason is not None:
                    finish_reason = choice.finish_reason
                delta = choice.delta
                for tc in getattr(delta, "tool_calls", None) or []:
                    idx = tc.index if tc.index is not None else len(tool_acc)
                    entry = tool_acc.setdefault(
                        idx, {"id": "", "name": "", "arguments": ""}
                    )
                    if tc.id:
                        entry["id"] = tc.id
                    fn = getattr(tc, "function", None)
                    if fn is not None:
                        if getattr(fn, "name", None):
                            entry["name"] += fn.name
                        if getattr(fn, "arguments", None):
                            entry["arguments"] += fn.arguments
                if getattr(delta, "content", None):
                    text_parts.append(delta.content)
                    if emit_deltas and not tool_acc and finish_reason != "tool_calls":
                        yield delta.content
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                close()

        if not saw_choice and not usage_tokens:
            raise LLMProviderError(
                f"LLM returned no choices (model={self.model})",
                status_code=502,
                kind="empty_response",
            )

        text = "".join(text_parts) or None
        raw_calls = [
            (entry["id"], entry["name"], entry["arguments"] or "{}")
            for _, entry in sorted(tool_acc.items())
        ]
        yield _build_llm_response(
            text=text,
            raw_calls=raw_calls,
            finish_reason=finish_reason,
            usage_tokens=usage_tokens,
            model=self.model,
        )


def _build_llm_response(
    *,
    text: str | None,
    raw_calls: list[tuple[str, str, str]],
    finish_reason: str | None,
    usage_tokens: int,
    model: str,
) -> LLMResponse:
    calls: list[ToolCall] = []
    for call_id, name, raw_args in raw_calls:
        try:
            args = json.loads(raw_args)
            err = None if isinstance(args, dict) else "Arguments must be a JSON object"
            args = args if isinstance(args, dict) else {}
        except json.JSONDecodeError as e:
            args, err = {}, f"Invalid JSON arguments: {e}"
        calls.append(ToolCall(call_id, name, args, err))

    if not calls and not text and finish_reason == "length":
        raise LLMProviderError(
            f"The model hit the output token limit before producing an answer (model={model}).",
            status_code=502,
            kind="truncated",
        )

    assistant_message: dict[str, Any] = {"role": "assistant", "content": text}
    if raw_calls:
        assistant_message["tool_calls"] = [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": raw_args},
            }
            for call_id, name, raw_args in raw_calls
        ]

    return LLMResponse(
        text=text,
        tool_calls=calls,
        assistant_message=assistant_message,
        finish_reason=finish_reason,
        usage_tokens=usage_tokens,
    )


def _translate_error(exc: Exception) -> LLMProviderError:
    if isinstance(exc, RateLimitError):
        return LLMProviderError(
            "Rate limit reached on the model server. Please try again shortly.",
            status_code=429,
            kind="rate_limit",
        )
    if isinstance(exc, APIConnectionError):
        return LLMProviderError(
            "Could not reach the model server.",
            status_code=502,
            kind="connection",
        )
    if isinstance(exc, APIStatusError):
        status = exc.status_code if exc.status_code in (429, 502, 503, 504) else 502
        return LLMProviderError(
            f"Model server error ({exc.status_code}).",
            status_code=status,
            kind=f"http_{exc.status_code}",
        )
    return LLMProviderError(
        f"LLM request failed ({type(exc).__name__}).",
        status_code=502,
        kind="error",
    )
