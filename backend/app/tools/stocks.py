from typing import ClassVar

from .base import Tool, ToolResult


class GetStockPrice(Tool):
    name = "get_stock_price"
    description = (
        "Get the latest closing price and 1-day change for a ticker. "
        "Indian stocks use .NS (NSE) or .BO (BSE), e.g. TCS.NS"
    )
    parameters: ClassVar[dict] = {
        "type": "object",
        "properties": {
            "ticker": {"type": "string", "description": "e.g. TCS.NS or AAPL"}
        },
        "required": ["ticker"],
    }

    def run(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, ticker: str
    ) -> ToolResult:
        import yfinance as yf  # imported here so tests need no network

        hist = yf.Ticker(ticker).history(period="5d")
        if hist.empty:
            return ToolResult.fail(f"No price data found for '{ticker}'")
        last = float(hist["Close"].iloc[-1])
        prev = float(hist["Close"].iloc[-2]) if len(hist) > 1 else last
        change_pct = 0.0 if prev == 0 else round((last - prev) / prev * 100, 2)
        return ToolResult.success(
            {
                "ticker": ticker,
                "price": round(last, 2),
                "prev_close": round(prev, 2),
                "change_pct": change_pct,
                "as_of": hist.index[-1].isoformat(),
            },
            source=f"yfinance:{ticker}",
        )
