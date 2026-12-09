from .registry import ToolRegistry
from .report_gap import ReportGap


def build_default_registry() -> ToolRegistry:
    from .calc import Calculate
    from .portfolio import GetPortfolio, GetPortfolioSummary
    from .stocks import GetStockPrice

    # To add a tool: write the class, add one line here.
    return (
        ToolRegistry()
        .register(GetStockPrice())
        .register(GetPortfolio())
        .register(GetPortfolioSummary())
        .register(Calculate())
        .register(ReportGap())
    )
