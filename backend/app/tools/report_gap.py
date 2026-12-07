from typing import ClassVar

from .base import Tool, ToolResult


class ReportGap(Tool):
    name = "report_gap"
    description = (
        "Call when you cannot fully answer because a tool, data source "
        "or permission is missing. Then tell the user plainly what you couldn't access."
    )
    parameters: ClassVar[dict] = {
        "type": "object",
        "properties": {
            "reason": {"type": "string"},
            "what_was_missing": {"type": "string"},
        },
        "required": ["reason", "what_was_missing"],
    }

    def run(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, reason: str, what_was_missing: str
    ) -> ToolResult:
        return ToolResult.success({"noted": True}, source="gap log")
