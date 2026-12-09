from collections.abc import Callable

from .registry import ToolRegistry
from .report_gap import ReportGap


def build_default_registry(
    load_holdings: Callable[[], list[dict] | None] | None = None,
    portfolio_source: str = "data/portfolio.json",
) -> ToolRegistry:
    from .calc import Calculate
    from .portfolio import GetPortfolio, GetPortfolioSummary
    from .stocks import GetStockPrice

    # To add a tool: write the class, add one line here.
    return (
        ToolRegistry()
        .register(GetStockPrice())
        .register(GetPortfolio(load_holdings, portfolio_source))
        .register(GetPortfolioSummary(load_holdings, portfolio_source))
        .register(Calculate())
        .register(ReportGap())
    )
