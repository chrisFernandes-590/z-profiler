from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    parse_error: str | None = None  # set when model responds with broken JSON


@dataclass
class LLMResponse:
    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    # The assistant message in OpenAI-style dict form, ready to append to history.
    assistant_message: dict[str, Any] = field(default_factory=dict)
    finish_reason: str | None = None
    usage_tokens: int = 0


class LLMProviderError(RuntimeError):
    """Raised when an LLM provider request fails or times out."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        kind: str = "error",
    ):
        super().__init__(message)
        self.status_code = status_code
        self.kind = kind


class LLMProvider(ABC):
    """Contract every provider must follow.

    Input : OpenAI-style message dicts + tool schemas.
    Output: an LLMResponse. The agent never sees provider-specific objects.
    """

    @abstractmethod
    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        *,
        tool_choice: str | None = None,
    ) -> LLMResponse: ...

    def stream_chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        *,
        tool_choice: str | None = None,
    ) -> Iterator[str | LLMResponse]:
        """Yield optional text chunks followed by the completed response."""
        if tool_choice is None:
            yield self.chat(messages, tools)
        else:
            yield self.chat(messages, tools, tool_choice=tool_choice)
