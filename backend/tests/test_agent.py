import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx2
import pytest
from app.agent.logger import FailureLogger
from app.agent.loop import Agent
from app.llm.base import LLMProvider, LLMProviderError, LLMResponse, ToolCall
from app.llm.openai_compatible_api import OpenAICompatibleProvider
from app.tools import build_default_registry
from app.tools.calc import Calculate
from fastapi import HTTPException
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    InternalServerError,
    RateLimitError,
)


class FakeProvider(LLMProvider):
    """Plays back scripted responses, so the loop can be tested offline."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def chat(self, messages, tools=None, *, tool_choice=None):
        self.calls.append(
            {"messages": list(messages), "tools": tools, "tool_choice": tool_choice}
        )
        return self.script.pop(0)


def tool_response(name, args, parse_error=None, usage_tokens=0):
    call = ToolCall("c1", name, args, parse_error)
    return LLMResponse(
        text=None,
        tool_calls=[call],
        assistant_message={"role": "assistant", "content": None},
        usage_tokens=usage_tokens,
    )


def final(text, usage_tokens=0):
    return LLMResponse(
        text=text,
        assistant_message={"role": "assistant", "content": text},
        usage_tokens=usage_tokens,
    )


def test_tool_then_answer(tmp_path):
    provider = FakeProvider(
        [
            tool_response("calculate", {"expression": "(3842-3900)*10"}),
            final("You are down 580."),
        ]
    )
    agent = Agent(
        provider, build_default_registry(), "sys", FailureLogger(tmp_path / "f.jsonl")
    )
    result = agent.run("am i down on tcs")
    assert result.answer == "You are down 580."
    assert result.evidence[0]["result"]["data"]["value"] == -580


def test_unknown_tool_is_logged(tmp_path):
    log = tmp_path / "f.jsonl"
    provider = FakeProvider(
        [tool_response("book_cab", {}), final("I can't book cabs.")]
    )
    Agent(provider, build_default_registry(), "sys", FailureLogger(log)).run(
        "book me a cab"
    )
    assert json.loads(log.read_text().splitlines()[0])["failure_type"] == "missing_tool"


def test_broken_json_does_not_crash(tmp_path):
    log = tmp_path / "f.jsonl"
    provider = FakeProvider(
        [
            tool_response("calculate", {}, "Invalid JSON arguments"),
            final("Sorry, try again."),
        ]
    )
    result = Agent(provider, build_default_registry(), "sys", FailureLogger(log)).run(
        "2+2"
    )
    assert result.answer == "Sorry, try again."
    assert "tool_error" in log.read_text()


def test_calculator_rejects_code():
    assert Calculate().run(expression="__import__('os').system('dir')").ok is False
    assert Calculate().run(expression="2**1000").ok is False


def test_provider_timeout_raises_llm_provider_error_without_retry(monkeypatch):
    sleep_mock = MagicMock()
    monkeypatch.setattr("app.llm.openai_compatible_api.time.sleep", sleep_mock)
    provider = OpenAICompatibleProvider(
        "https://example.com/v1", "k", "m", max_retries=2, timeout=5.0, stream=False
    )
    req = httpx2.Request("POST", "https://example.com/v1/chat/completions")
    provider.client = MagicMock()
    provider.client.chat.completions.create.side_effect = APITimeoutError(request=req)

    with pytest.raises(LLMProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])
    assert exc_info.value.status_code == 504
    assert exc_info.value.kind == "timeout"
    assert provider.client.chat.completions.create.call_count == 1
    sleep_mock.assert_not_called()


def test_provider_503_raises_llm_provider_error(monkeypatch):
    monkeypatch.setattr("app.llm.openai_compatible_api.time.sleep", lambda _: None)
    provider = OpenAICompatibleProvider(
        "https://example.com/v1", "k", "m", max_retries=1, timeout=5.0, stream=False
    )
    req = httpx2.Request("POST", "https://example.com/v1/chat/completions")
    resp = httpx2.Response(503, request=req)
    provider.client = MagicMock()
    provider.client.chat.completions.create.side_effect = InternalServerError(
        "queue max_wait_ms limit reached", response=resp, body=None
    )

    with pytest.raises(LLMProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])
    assert exc_info.value.status_code == 503
    assert exc_info.value.kind == "http_503"
    assert provider.client.chat.completions.create.call_count == 2


def test_provider_auth_connection_and_rate_limit_errors(monkeypatch):
    monkeypatch.setattr("app.llm.openai_compatible_api.time.sleep", lambda _: None)
    req = httpx2.Request("POST", "https://example.com/v1/chat/completions")

    provider = OpenAICompatibleProvider(
        "https://example.com/v1", "k", "m", max_retries=1, timeout=5.0, stream=False
    )
    provider.client = MagicMock()
    provider.client.chat.completions.create.side_effect = AuthenticationError(
        "bad key", response=httpx2.Response(401, request=req), body=None
    )
    with pytest.raises(LLMProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])
    assert exc_info.value.status_code == 401
    assert exc_info.value.kind == "auth"
    assert provider.client.chat.completions.create.call_count == 1

    provider.client.chat.completions.create.reset_mock()
    provider.client.chat.completions.create.side_effect = APIConnectionError(request=req)
    with pytest.raises(LLMProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])
    assert exc_info.value.status_code == 502
    assert exc_info.value.kind == "connection"
    assert provider.client.chat.completions.create.call_count == 2

    provider.client.chat.completions.create.reset_mock()
    provider.client.chat.completions.create.side_effect = RateLimitError(
        "too many requests", response=httpx2.Response(429, request=req), body=None
    )
    with pytest.raises(LLMProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])
    assert exc_info.value.status_code == 429
    assert exc_info.value.kind == "rate_limit"


def test_provider_truncated_reasoning_raises_llm_provider_error():
    provider = OpenAICompatibleProvider(
        "https://example.com/v1", "k", "m", stream=False, max_tokens=20
    )
    msg = MagicMock(content=None, tool_calls=None)
    choice = MagicMock(message=msg, finish_reason="length")
    provider.client = MagicMock()
    provider.client.chat.completions.create.return_value = MagicMock(
        choices=[choice], usage=MagicMock(total_tokens=20)
    )

    with pytest.raises(LLMProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "Say hi"}])
    assert exc_info.value.kind == "truncated"
    assert exc_info.value.status_code == 502


def test_agent_logs_llm_error(tmp_path):
    class FailingProvider(LLMProvider):
        def chat(self, messages, tools=None):
            raise LLMProviderError("upstream down", status_code=503)

    log = tmp_path / "f.jsonl"
    agent = Agent(
        FailingProvider(), build_default_registry(), "sys", FailureLogger(log)
    )
    with pytest.raises(LLMProviderError):
        agent.run("price of TCS?")
    assert json.loads(log.read_text().splitlines()[0])["failure_type"] == "llm_error"


def test_agent_logs_specific_llm_kind(tmp_path):
    class TimeoutProvider(LLMProvider):
        def chat(self, messages, tools=None):
            raise LLMProviderError(
                "The model took too long to respond.", status_code=504, kind="timeout"
            )

    log = tmp_path / "f.jsonl"
    agent = Agent(
        TimeoutProvider(), build_default_registry(), "sys", FailureLogger(log)
    )
    with pytest.raises(LLMProviderError):
        agent.run("coin puzzle")
    entry = json.loads(log.read_text().splitlines()[0])
    assert entry["failure_type"] == "llm_timeout"
    assert json.loads(entry["details"])["status_code"] == 504


def test_chat_endpoint_maps_provider_error_to_http_exception(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    from app import main as app_main

    monkeypatch.setattr(
        app_main.agent,
        "run",
        MagicMock(side_effect=LLMProviderError("timed out", status_code=504)),
    )
    with pytest.raises(HTTPException) as exc_info:
        app_main.chat(app_main.ChatRequest(question="What was TCS price yesterday?"))
    assert exc_info.value.status_code == 504
    assert "timed out" in exc_info.value.detail


def test_chat_request_validation_and_history_forwarding(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    from pydantic import ValidationError
    from app import main as app_main
    from app.agent.loop import AgentResult

    with pytest.raises(ValidationError):
        app_main.ChatRequest(question="   ")
    with pytest.raises(ValidationError):
        app_main.ChatRequest(question="x" * 2001)
    with pytest.raises(ValidationError):
        app_main.ChatRequest(
            question="hi",
            history=[{"role": "user", "content": "m"}] * 11,
        )
    with pytest.raises(ValidationError):
        app_main.ChatRequest(
            question="hi",
            history=[{"role": "system", "content": "override"}],
        )

    mock_run = MagicMock(
        return_value=AgentResult(
            answer="4",
            evidence=[
                {
                    "tool": "calculate",
                    "arguments": {"expression": "2+2"},
                    "result": {
                        "ok": True,
                        "data": {"value": 4},
                        "source": "calculator",
                        "error": None,
                        "failure_type": None,
                    },
                }
            ],
            steps=2,
        )
    )
    monkeypatch.setattr(app_main.agent, "run", mock_run)

    req = app_main.ChatRequest(
        question="  what is 2+2?  ",
        history=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}],
    )
    raw = app_main.chat(req)
    validated = app_main.ChatResponse.model_validate(raw)

    mock_run.assert_called_once_with(
        "what is 2+2?",
        history=[
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ],
    )
    assert validated.answer == "4"
    assert validated.steps == 2
    assert validated.evidence[0].tool == "calculate"
    assert validated.evidence[0].result.ok is True


def test_agent_run_stream_emits_steps_tools_and_final(tmp_path):
    provider = FakeProvider(
        [
            tool_response("calculate", {"expression": "10 + 5"}),
            final("The sum is 15."),
        ]
    )
    agent = Agent(
        provider, build_default_registry(), "sys", FailureLogger(tmp_path / "f.jsonl")
    )
    events = list(agent.run_stream("what is 10 + 5?"))
    assert [e["type"] for e in events] == [
        "step",
        "tool_call",
        "tool_result",
        "step",
        "final",
    ]
    assert events[0]["step"] == 1
    assert events[1]["tool"] == "calculate"
    assert events[2]["result"]["data"]["value"] == 15
    assert events[3]["step"] == 2
    assert events[4]["answer"] == "The sum is 15."
    assert events[4]["steps"] == 2


def test_report_gap_is_logged(tmp_path):
    log = tmp_path / "f.jsonl"
    args = {"reason": "no email integration", "what_was_missing": "inbox"}
    provider = FakeProvider(
        [tool_response("report_gap", args), final("I cannot access your email.")]
    )
    result = Agent(provider, build_default_registry(), "sys", FailureLogger(log)).run(
        "check my emails"
    )
    assert result.answer == "I cannot access your email."
    entry = json.loads(log.read_text().splitlines()[0])
    assert entry["failure_type"] == "reported_gap"
    assert json.loads(entry["details"]) == args


def test_budget_steps_exhausted_forces_wrapup(tmp_path):
    log = tmp_path / "f.jsonl"
    provider = FakeProvider(
        [
            tool_response("calculate", {"expression": "10+5"}),
            tool_response("calculate", {"expression": "20+5"}),
            final("Partial answer: 15 and 25, couldn't finish the rest."),
        ]
    )
    agent = Agent(
        provider,
        build_default_registry(),
        "sys",
        FailureLogger(log),
        max_steps=2,
    )
    result = agent.run("compute a bunch of sums")
    assert result.answer == "Partial answer: 15 and 25, couldn't finish the rest."
    assert result.steps == 2
    assert len(result.evidence) == 2
    assert provider.calls[-1]["tool_choice"] == "none"
    assert provider.calls[-1]["tools"] is not None
    entry = json.loads(log.read_text().splitlines()[0])
    assert entry["failure_type"] == "budget_exhausted"
    assert json.loads(entry["details"])["reason"] == "steps"


def test_budget_tokens_exhausted_forces_wrapup(tmp_path):
    log = tmp_path / "f.jsonl"
    provider = FakeProvider(
        [
            tool_response("calculate", {"expression": "2+2"}, usage_tokens=600),
            final("Token limit wrap-up: 2+2 is 4."),
        ]
    )
    agent = Agent(
        provider,
        build_default_registry(),
        "sys",
        FailureLogger(log),
        max_steps=12,
        max_tokens=500,
    )
    result = agent.run("what is 2+2?")
    assert result.answer == "Token limit wrap-up: 2+2 is 4."
    assert result.steps == 1
    entry = json.loads(log.read_text().splitlines()[0])
    assert entry["failure_type"] == "budget_exhausted"
    details = json.loads(entry["details"])
    assert details["reason"] == "tokens"
    assert details["tokens"] == 600


def test_budget_time_exhausted_forces_wrapup(tmp_path, monkeypatch):
    log = tmp_path / "f.jsonl"
    ticks = iter([0.0, 0.5, 50.0, 50.0])
    monkeypatch.setattr("app.agent.loop.time.monotonic", lambda: next(ticks))
    provider = FakeProvider(
        [
            tool_response("calculate", {"expression": "3+3"}),
            final("Time wrap-up: 3+3 is 6."),
        ]
    )
    agent = Agent(
        provider,
        build_default_registry(),
        "sys",
        FailureLogger(log),
        max_seconds=45.0,
    )
    result = agent.run("what is 3+3?")
    assert result.answer == "Time wrap-up: 3+3 is 6."
    entry = json.loads(log.read_text().splitlines()[0])
    assert entry["failure_type"] == "budget_exhausted"
    assert json.loads(entry["details"])["reason"] == "time"


def test_per_request_tool_cache_skips_duplicate_execution(tmp_path):
    registry = build_default_registry()
    original_execute = registry.execute
    mock_execute = MagicMock(side_effect=original_execute)
    registry.execute = mock_execute

    provider = FakeProvider(
        [
            tool_response("calculate", {"expression": "6*7"}),
            tool_response("calculate", {"expression": "6*7"}),
            final("42"),
        ]
    )
    result = Agent(provider, registry, "sys", FailureLogger(tmp_path / "f.jsonl")).run(
        "6*7"
    )
    assert result.answer == "42"
    assert mock_execute.call_count == 1
    assert len(result.evidence) == 2


def test_provider_captures_usage_tokens_and_passes_tool_choice():
    provider = OpenAICompatibleProvider("https://example.com/v1", "k", "m", stream=False)
    msg = MagicMock(content="done", tool_calls=None)
    choice = MagicMock(message=msg, finish_reason="stop")
    usage = MagicMock(total_tokens=123)
    provider.client = MagicMock()
    provider.client.chat.completions.create.return_value = MagicMock(
        choices=[choice], usage=usage
    )

    resp = provider.chat(
        [{"role": "user", "content": "hi"}],
        tools=[{"type": "function", "function": {"name": "x"}}],
        tool_choice="none",
    )
    assert resp.usage_tokens == 123
    call_kwargs = provider.client.chat.completions.create.call_args.kwargs
    assert call_kwargs["tool_choice"] == "none"
    assert call_kwargs["max_tokens"] == 4096


def test_provider_stream_assembles_tool_calls_text_and_usage():
    provider = OpenAICompatibleProvider("https://example.com/v1", "k", "m", stream=True)

    c1 = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=None,
                delta=SimpleNamespace(
                    content="Hel",
                    tool_calls=[
                        SimpleNamespace(
                            index=0,
                            id="call_1",
                            function=SimpleNamespace(name="calculate", arguments='{"expr'),
                        )
                    ],
                ),
            )
        ],
        usage=None,
    )
    c2 = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="tool_calls",
                delta=SimpleNamespace(
                    content="lo",
                    tool_calls=[
                        SimpleNamespace(
                            index=0,
                            id=None,
                            function=SimpleNamespace(name="", arguments='ession": "2+2"}'),
                        )
                    ],
                ),
            )
        ],
        usage=None,
    )
    c3 = SimpleNamespace(choices=[], usage=SimpleNamespace(total_tokens=42))

    stream_mock = MagicMock()
    stream_mock.__iter__.return_value = iter([c1, c2, c3])
    provider.client = MagicMock()
    provider.client.chat.completions.create.return_value = stream_mock

    resp = provider.chat([{"role": "user", "content": "2+2"}])
    assert resp.text == "Hello"
    assert resp.finish_reason == "tool_calls"
    assert resp.usage_tokens == 42
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].id == "call_1"
    assert resp.tool_calls[0].name == "calculate"
    assert resp.tool_calls[0].arguments == {"expression": "2+2"}
    stream_mock.close.assert_called_once()


def test_agent_emits_text_while_provider_stream_is_open():
    provider = OpenAICompatibleProvider("https://example.com/v1", "k", "m")

    def chunk(content, finish_reason=None):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason=finish_reason,
                    delta=SimpleNamespace(content=content, tool_calls=None),
                )
            ],
            usage=None,
        )

    stream_mock = MagicMock()
    stream_mock.__iter__.return_value = iter([chunk("Hel"), chunk("lo", "stop")])
    provider.client = MagicMock()
    provider.client.chat.completions.create.return_value = stream_mock

    events = Agent(provider, build_default_registry(), "sys").run_stream("Say hello")

    assert next(events)["type"] == "step"
    assert next(events) == {"type": "delta", "text": "Hel"}
    stream_mock.close.assert_not_called()
    assert next(events) == {"type": "delta", "text": "lo"}
    assert list(events) == [
        {"type": "final", "answer": "Hello", "evidence": [], "steps": 1}
    ]
    stream_mock.close.assert_called_once()


def test_provider_stream_wall_clock_timeout(monkeypatch):
    ticks = iter([0.0, 10.0])
    monkeypatch.setattr("app.llm.openai_compatible_api.time.monotonic", lambda: next(ticks))
    provider = OpenAICompatibleProvider(
        "https://example.com/v1", "k", "m", timeout=5.0, stream=True
    )
    chunk = MagicMock(
        choices=[MagicMock(finish_reason=None, delta=MagicMock(content="hi", tool_calls=None))],
        usage=None,
    )
    stream_mock = MagicMock()
    stream_mock.__iter__.return_value = iter([chunk])
    provider.client = MagicMock()
    provider.client.chat.completions.create.return_value = stream_mock

    with pytest.raises(LLMProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])
    assert exc_info.value.kind == "timeout"
    assert exc_info.value.status_code == 504
    stream_mock.close.assert_called_once()


def test_stock_aliases_and_failure_hint(monkeypatch):
    import pandas as pd
    from app.tools.stocks import fetch_stock_price, resolve_ticker

    assert resolve_ticker("Nifty.NS") == "^NSEI"
    assert resolve_ticker("NIFTY50") == "^NSEI"
    assert resolve_ticker("sensex") == "^BSESN"
    assert resolve_ticker("TCS.NS") == "TCS.NS"

    fake_ticker = MagicMock()
    fake_ticker.history.return_value = pd.DataFrame()
    monkeypatch.setattr("yfinance.Ticker", lambda symbol: fake_ticker)

    res = fetch_stock_price("UNKNOWN.NS")
    assert res.ok is False
    assert "^NSEI" in (res.error or "")
    assert "^BSESN" in (res.error or "")


def test_get_portfolio_summary_computes_pnl(tmp_path, monkeypatch):
    from app.tools import portfolio as portfolio_mod
    from app.tools.base import ToolResult

    portfolio_file = tmp_path / "portfolio.json"
    portfolio_file.write_text(
        json.dumps(
            [
                {"ticker": "TCS.NS", "quantity": 10, "buy_price": 2500.0},
                {"ticker": "INFY.NS", "quantity": 5, "buy_price": 1000.0},
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(portfolio_mod, "DATA_FILE", portfolio_file)

    quotes = {
        "TCS.NS": ToolResult.success(
            {
                "ticker": "TCS.NS",
                "price": 2700.0,
                "prev_close": 2650.0,
                "change_pct": 1.89,
                "as_of": "2026-12-08",
            },
            source="yfinance:TCS.NS",
        ),
        "INFY.NS": ToolResult.success(
            {
                "ticker": "INFY.NS",
                "price": 900.0,
                "prev_close": 920.0,
                "change_pct": -2.17,
                "as_of": "2026-12-08",
            },
            source="yfinance:INFY.NS",
        ),
    }
    monkeypatch.setattr(portfolio_mod, "fetch_stock_price", lambda t: quotes[t])

    res = portfolio_mod.GetPortfolioSummary().run()
    assert res.ok is True
    assert res.data["total_invested"] == 30000.0
    assert res.data["total_current_value"] == 31500.0
    assert res.data["total_pnl"] == 1500.0
    assert res.data["total_pnl_pct"] == 5.0
    assert res.data["holdings"][0]["pnl"] == 2000.0
    assert res.data["holdings"][1]["pnl"] == -500.0
