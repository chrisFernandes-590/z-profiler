from typing import ClassVar

from .base import Tool, ToolResult

ALIASES: dict[str, str] = {
    "NIFTY": "^NSEI",
    "NIFTY50": "^NSEI",
    "NIFTY 50": "^NSEI",
    "SENSEX": "^BSESN",
}


def resolve_ticker(raw: str) -> str:
    """Resolve common index aliases to Yahoo Finance symbols."""
    cleaned = raw.strip()
    key = cleaned.upper().replace(".NS", "").replace(".BO", "").strip()
    return ALIASES.get(key, cleaned)


def fetch_stock_price(raw_ticker: str) -> ToolResult:
    """Fetch the latest closing price and 1-day change for a stock or index."""
    import yfinance as yf  # imported here so tests need no network

    ticker = resolve_ticker(raw_ticker)
    hist = yf.Ticker(ticker).history(period="5d")
    if hist.empty:
        return ToolResult.fail(
            f"No data for '{raw_ticker}'. Indian stocks use .NS (NSE) or .BO (BSE); "
            "indices use symbols like ^NSEI (Nifty 50) and ^BSESN (Sensex)."
        )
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


class GetStockPrice(Tool):
    name = "get_stock_price"
    description = (
        "Get the latest closing price and 1-day change for a ticker. "
        "Indian stocks use .NS (NSE) or .BO (BSE), e.g. TCS.NS; "
        "indices use ^NSEI (Nifty 50) or ^BSESN (Sensex)."
    )
    parameters: ClassVar[dict] = {
        "type": "object",
        "properties": {
            "ticker": {"type": "string", "description": "e.g. TCS.NS, AAPL, ^NSEI"}
        },
        "required": ["ticker"],
    }

    def run(  # pyright: ignore[reportIncompatibleMethodOverride]
        self, ticker: str
    ) -> ToolResult:
        return fetch_stock_price(ticker)
