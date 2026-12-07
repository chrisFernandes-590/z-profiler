from .base import Tool, ToolResult


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> "ToolRegistry":
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' already registered")
        self._tools[tool.name] = tool
        return self

    def schemas(self) -> list[dict]:
        return [t.schema() for t in self._tools.values()]

    def execute(self, name: str, arguments: dict) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult.fail(
                f"Unknown tool '{name}'. Available: {list(self._tools)}",
                "missing_tool",
            )
        if tool.requires_confirmation:
            return ToolResult.fail(
                f"'{name}' needs user confirmation and was not run.",
                "permission_blocked",
            )
        try:
            return tool.run(**arguments)
        except TypeError as e:  # wrong or missing arguments
            return ToolResult.fail(f"Bad arguments for '{name}': {e}")
        except Exception as e:  # noqa: BLE001  # never let a tool crash the agent
            return ToolResult.fail(f"'{name}' failed: {e}")
