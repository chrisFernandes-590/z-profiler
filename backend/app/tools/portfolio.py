import json
from pathlib import Path
from typing import ClassVar

from .base import Tool, ToolResult

DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "portfolio.json"


class GetPortfolio(Tool):
    name = "get_portfolio"
    description = (
        "Return the user's current stock holdings only: ticker, quantity, buy price. "
        "Contains NO purchase dates, order history or spending."
    )
    parameters: ClassVar[dict] = {"type": "object", "properties": {}}

    def run(self) -> ToolResult:  # pyright: ignore[reportIncompatibleMethodOverride]
        if not DATA_FILE.exists():
            return ToolResult.fail("No portfolio file found", "missing_data_source")
        holdings = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        return ToolResult.success(holdings, source="data/portfolio.json")
