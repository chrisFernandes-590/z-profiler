import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import ClassVar

from .base import Tool, ToolResult
from .stocks import fetch_stock_price

DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "portfolio.json"


def _load_holdings() -> list[dict] | None:
    if not DATA_FILE.exists():
        return None
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


class GetPortfolio(Tool):
    name = "get_portfolio"
    description = (
        "Return the user's current stock holdings only: ticker, quantity, buy price. "
        "Contains NO purchase dates, order history or spending."
    )
    parameters: ClassVar[dict] = {"type": "object", "properties": {}}

    def __init__(
        self,
        load_holdings: Callable[[], list[dict] | None] | None = None,
        source: str = "data/portfolio.json",
    ):
        self.load_holdings = load_holdings or _load_holdings
        self.source = source

    def run(self) -> ToolResult:  # pyright: ignore[reportIncompatibleMethodOverride]
        holdings = self.load_holdings()
        if holdings is None:
            return ToolResult.fail("No portfolio file found", "missing_data_source")
        return ToolResult.success(holdings, source=self.source)


class GetPortfolioSummary(GetPortfolio):
    name = "get_portfolio_summary"
    description = (
        "Read the user's stock portfolio, fetch live prices for every holding, "
        "and compute invested amount, current value, and profit/loss (P&L) per holding "
        "and in total. Use this for questions about portfolio value, profit, loss, or returns."
    )
    def run(self) -> ToolResult:  # pyright: ignore[reportIncompatibleMethodOverride]
        holdings = self.load_holdings()
        if holdings is None:
            return ToolResult.fail("No portfolio file found", "missing_data_source")
        if not holdings:
            return ToolResult.success(
                {
                    "holdings": [],
                    "total_invested": 0.0,
                    "total_current_value": 0.0,
                    "total_pnl": 0.0,
                    "total_pnl_pct": 0.0,
                },
                source=self.source,
            )

        tickers = [h["ticker"] for h in holdings]
        with ThreadPoolExecutor(max_workers=min(len(tickers), 8)) as pool:
            quotes = list(pool.map(fetch_stock_price, tickers))

        summarized: list[dict] = []
        errors: list[dict] = []
        total_invested = 0.0
        total_current_value = 0.0

        for holding, quote in zip(holdings, quotes, strict=True):
            qty = float(holding["quantity"])
            buy_price = float(holding["buy_price"])
            invested = round(qty * buy_price, 2)

            if not quote.ok or not isinstance(quote.data, dict):
                errors.append({"ticker": holding["ticker"], "error": quote.error})
                summarized.append(
                    {
                        "ticker": holding["ticker"],
                        "quantity": qty,
                        "buy_price": buy_price,
                        "invested": invested,
                        "error": quote.error,
                    }
                )
                continue

            current_price = float(quote.data["price"])
            current_value = round(qty * current_price, 2)
            pnl = round(current_value - invested, 2)
            pnl_pct = round((pnl / invested) * 100, 2) if invested else 0.0

            total_invested += invested
            total_current_value += current_value
            summarized.append(
                {
                    "ticker": quote.data["ticker"],
                    "quantity": qty,
                    "buy_price": buy_price,
                    "current_price": current_price,
                    "day_change_pct": quote.data["change_pct"],
                    "invested": invested,
                    "current_value": current_value,
                    "pnl": pnl,
                    "pnl_pct": pnl_pct,
                    "as_of": quote.data["as_of"],
                }
            )

        total_invested = round(total_invested, 2)
        total_current_value = round(total_current_value, 2)
        total_pnl = round(total_current_value - total_invested, 2)
        total_pnl_pct = (
            round((total_pnl / total_invested) * 100, 2) if total_invested else 0.0
        )

        if len(errors) == len(holdings):
            return ToolResult.fail(
                "Could not fetch prices for any portfolio holding.",
                "upstream_error",
            )

        payload: dict = {
            "holdings": summarized,
            "total_invested": total_invested,
            "total_current_value": total_current_value,
            "total_pnl": total_pnl,
            "total_pnl_pct": total_pnl_pct,
        }
        if errors:
            payload["partial"] = True
            payload["errors"] = errors

        return ToolResult.success(payload, source=f"{self.source} + yfinance")
