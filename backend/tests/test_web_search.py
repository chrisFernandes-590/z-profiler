import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient

from app.tools import web_search
from app.tools.answer_sources import finalize_answer
from app.tools.web_search import WEB_SEARCH, WebSearch, assign_web_ids
from test_agent import FakeProvider, final, tool_response


def brave_results(*results):
    return SimpleNamespace(status_code=200, json=lambda: {"web": {"results": list(results)}})


def test_web_search_sanitizes_links_and_numbers_sources_across_queries(monkeypatch):
    first = {
        "url": "https://example.org/one", "title": "<strong>First</strong>",
        "description": "Apples &amp; pears",
    }
    second = {"url": "https://example.org/two", "title": "Second"}
    mock = Mock(side_effect=[
        brave_results(first, first, {"url": "javascript:alert(1)"}, {"url": "https://u:p@example.org"}),
        brave_results(second, first),
    ])
    monkeypatch.setattr(web_search.requests, "get", mock)
    tool = WebSearch("test-key")
    ids = {}
    first_result = tool.run("orchards")
    assign_web_ids(first_result, ids)
    results = first_result.data["results"]
    assert results == [{
        "id": "W1", "url": first["url"], "title": "First", "excerpt": "Apples & pears",
    }]
    second_result = tool.run("fruit trees")
    assign_web_ids(second_result, ids)
    assert [result["id"] for result in second_result.data["results"]] == ["W2", "W1"]
    assert mock.call_args.kwargs["params"]["q"] == "fruit trees"
    assert mock.call_args.kwargs["allow_redirects"] is False


def test_web_search_timeout_returns_a_tool_error(monkeypatch):
    monkeypatch.setattr(web_search.requests, "get", Mock(side_effect=requests.Timeout))
    result = WebSearch("test-key").run("orchards")
    assert not result.ok
    assert result.failure_type == "upstream_error"


def test_wikipedia_works_without_a_key_and_tavily_requests_basic_search(monkeypatch):
    wiki = Mock(return_value=SimpleNamespace(status_code=200, json=lambda: {
        "query": {"search": [{"pageid": 123, "title": "Matrix", "snippet": "Math"}]},
    }))
    tavily = Mock(return_value=SimpleNamespace(status_code=200, json=lambda: {
        "results": [{"url": "https://example.org", "title": "Math", "content": "A result"}],
    }))
    monkeypatch.setattr(web_search.requests, "get", wiki)
    monkeypatch.setattr(web_search.requests, "post", tavily)
    background = WebSearch().run("matrix")
    assert background.source == "Wikipedia"
    assert background.data["results"][0]["url"] == "https://en.wikipedia.org/?curid=123"
    search = WebSearch(tavily_key="test-key").run("matrix")
    assert search.source == "Tavily"
    assert search.data["results"][0]["excerpt"] == "A result"
    assert tavily.call_args.kwargs["json"]["search_depth"] == "basic"


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream"])
def test_web_search_links_and_validated_citations_in_chat(monkeypatch, endpoint):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    from app import main

    class StreamingProvider(FakeProvider):
        def stream_chat(self, messages, tools=None, *, tool_choice=None):
            result = self.chat(messages, tools, tool_choice=tool_choice)
            if result.text:
                yield result.text
            yield result

    provider = StreamingProvider([
        tool_response(WEB_SEARCH, {"query": "public orchard statistics"}),
        final("A first draft without citations."),
        final("The report covers orchards [W1](https://wrong.example) and fruit [W99]."),
    ])
    monkeypatch.setattr(main, "neon", None)
    monkeypatch.setattr(main, "web_search_key", "test-key")
    monkeypatch.setattr(main, "provider", provider)
    monkeypatch.setattr(web_search.requests, "get", Mock(return_value=brave_results({
        "url": "https://example.org/report", "title": "Orchard report", "description": "Data about orchards.",
    })))
    with TestClient(main.app) as client:
        response = client.post(endpoint, json={"question": "Search the web for orchard statistics"})

    assert response.status_code == 200
    if endpoint.endswith("/stream"):
        events = [json.loads(line) for line in response.text.splitlines()]
        result_event = next(event for event in events if event["type"] == "tool_result")
        assert result_event["result"]["data"]["results"][0]["url"] == "https://example.org/report"
        assert all(not event["text"] for event in events if event["type"] == "delta")
        answer = events[-1]
    else:
        answer = response.json()

    assert "[W1]" in answer["answer"] and "[W99]" not in answer["answer"]
    assert "wrong.example" not in answer["answer"]
    assert [source["url"] for source in answer["citations"]] == ["https://example.org/report"]
    assert len(provider.calls) == 3
    assert provider.calls[-1]["tool_choice"] == "none"


def test_web_answer_and_document_citations_coexist():
    web = {"id": "W1", "title": "Public data", "url": "https://example.org/data", "excerpt": "Web excerpt."}
    doc = {"id": "S1", "file_id": "abc", "filename": "notes.txt", "location": "Page 1", "excerpt": "Notes."}
    evidence = [
        {"tool": WEB_SEARCH, "result": {"ok": True, "data": {"results": [web]}}},
        {"tool": "search_chat_files", "result": {"ok": True, "data": {"passages": [doc]}}},
    ]
    answer, citations = finalize_answer("The report [W1] agrees with the notes [S1].", evidence)
    assert "[W1]" in answer and "[S1]" in answer
    assert citations == [doc, web]
