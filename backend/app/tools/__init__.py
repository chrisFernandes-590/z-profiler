from .registry import ToolRegistry


def build_default_registry() -> ToolRegistry:
    from .calc import Calculate
    from .portfolio import GetPortfolio
    from .stocks import GetStockPrice

    # To add a tool: write the class, add one line here.
    return (
        ToolRegistry()
        .register(GetStockPrice())
        .register(GetPortfolio())
        .register(Calculate())
    )
