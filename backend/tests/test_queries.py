import json
import os
from pathlib import Path

import pytest
from app.agent.loop import Agent
from app.agent.prompt import SYSTEM_PROMPT
from app.llm.base import LLMProviderError
from app.llm.factory import get_provider
from app.tools import build_default_registry

QUERIES_FILE = Path(__file__).parent / "queries.json"


def _load_queries() -> list[dict]:
    return json.loads(QUERIES_FILE.read_text(encoding="utf-8"))


def test_queries_json_schema():
    cases = _load_queries()
    assert len(cases) >= 3
    registered = {s["function"]["name"] for s in build_default_registry().schemas()}
    for case in cases:
        assert case["query"]
        assert case["pass_condition"]
        assert isinstance(case.get("history", []), list)
        allowed_errors = case.get("allowed_error_kinds", [])
        assert isinstance(allowed_errors, list)
        assert all(isinstance(k, str) and k for k in allowed_errors)
        for tool_name in case.get("forbidden_tools", []):
            assert tool_name in registered
        for tool_name in case.get("required_tools", []):
            assert tool_name in registered


@pytest.mark.skipif(
    not os.getenv("RUN_LIVE_EVAL"),
    reason="Set RUN_LIVE_EVAL=1 to run live LLM evaluation against tests/queries.json",
)
@pytest.mark.parametrize("case", _load_queries(), ids=lambda c: c["id"])
def test_live_query(case: dict):
    agent = Agent(get_provider(), build_default_registry(), SYSTEM_PROMPT)
    allowed_errors = case.get("allowed_error_kinds", [])
    try:
        result = agent.run(case["query"], history=case.get("history") or None)
    except LLMProviderError as exc:
        if exc.kind in allowed_errors:
            assert str(exc)
            return
        raise

    called_tools = {item["tool"] for item in result.evidence}

    for forbidden in case.get("forbidden_tools", []):
        assert forbidden not in called_tools, (
            f"Called forbidden tool '{forbidden}'; answer={result.answer!r}"
        )
    for required in case.get("required_tools", []):
        assert required in called_tools, (
            f"Missing required tool '{required}'; answer={result.answer!r}"
        )
