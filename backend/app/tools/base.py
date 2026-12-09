from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar


@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    source: str = ""  # shown as evidence in the UI
    error: str | None = None
    failure_type: str | None = None  # feeds the failure log

    @classmethod
    def success(cls, data: Any, source: str) -> ToolResult:
        return cls(ok=True, data=data, source=source)

    @classmethod
    def fail(cls, error: str, failure_type: str = "tool_error") -> ToolResult:
        return cls(ok=False, error=error, failure_type=failure_type)

    def to_message(self) -> str:
        return json.dumps(
            {
                "ok": self.ok,
                "data": self.data,
                "source": self.source,
                "error": self.error,
            },
            default=str,
        )


class Tool(ABC):
    name: str
    description: str
    parameters: ClassVar[dict]  # JSON Schema for the arguments
    requires_confirmation: bool = False  # True for anything that writes or sends
    sensitive_arguments: ClassVar[frozenset[str]] = frozenset()
    cache_result: ClassVar[bool] = True

    @abstractmethod
    def run(self, **kwargs) -> ToolResult: ...

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }
