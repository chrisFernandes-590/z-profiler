import ast
import operator as op
from typing import ClassVar

from .base import Tool, ToolResult

_OPS = {
    ast.Add: op.add,
    ast.Sub: op.sub,
    ast.Mult: op.mul,
    ast.Div: op.truediv,
    ast.Pow: op.pow,
    ast.Mod: op.mod,
    ast.FloorDiv: op.floordiv,
}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent too large")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval(node.operand)
        return -v if isinstance(node.op, ast.USub) else v
    raise ValueError("Only plain arithmetic is allowed")


class Calculate(Tool):
    name = "calculate"
    description = (
        "Evaluate an arithmetic expression such as (3842-3900)*10. "
        "Use this for ALL maths; never calculate in your head."
    )
    parameters: ClassVar[dict] = {
        "type": "object",
        "properties": {"expression": {"type": "string"}},
        "required": ["expression"],
    }

    def run(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, expression: str
    ) -> ToolResult:
        try:
            value = _eval(ast.parse(expression, mode="eval"))
        except (
            SyntaxError,
            ValueError,
            ArithmeticError,
            TypeError,
            RecursionError,
        ) as e:
            return ToolResult.fail(f"Cannot evaluate '{expression}': {e}")
        return ToolResult.success(
            {"expression": expression, "value": value}, source="calculator"
        )
