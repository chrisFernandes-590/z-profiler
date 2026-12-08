import json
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
from openai import APITimeoutError, InternalServerError


class FakeProvider(LLMProvider):
    """Plays back scripted responses, so the loop can be tested offline."""

    def __init__(self, script):
        self.script = list(script)

    def chat(self, messages, tools=None):
        return self.script.pop(0)


def tool_response(name, args, parse_error=None):
    call = ToolCall("c1", name, args, parse_error)
    return LLMResponse(
        text=None,
        tool_calls=[call],
        assistant_message={"role": "assistant", "content": None},
    )


def final(text):
    return LLMResponse(
        text=text, assistant_message={"role": "assistant", "content": text}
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


def test_provider_timeout_raises_llm_provider_error(monkeypatch):
    monkeypatch.setattr("app.llm.openai_compatible_api.time.sleep", lambda _: None)
    provider = OpenAICompatibleProvider(
        "https://example.com/v1", "k", "m", max_retries=1, timeout=5.0
    )
    req = httpx2.Request("POST", "https://example.com/v1/chat/completions")
    provider.client = MagicMock()
    provider.client.chat.completions.create.side_effect = APITimeoutError(request=req)

    with pytest.raises(LLMProviderError) as exc_info:
        provider.chat([{"role": "user", "content": "hi"}])
    assert exc_info.value.status_code == 504
    assert provider.client.chat.completions.create.call_count == 2


def test_provider_503_raises_llm_provider_error(monkeypatch):
    monkeypatch.setattr("app.llm.openai_compatible_api.time.sleep", lambda _: None)
    provider = OpenAICompatibleProvider(
        "https://example.com/v1", "k", "m", max_retries=1, timeout=5.0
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
