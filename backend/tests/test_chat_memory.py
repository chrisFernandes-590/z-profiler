"""Set CHAT_TEST_DATABASE_URL to run integration checks on a disposable Postgres database."""

import json
import os
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.agent.loop import Agent
from app.chat_memory import ChatMemory, TurnConflict, apply_chat_memory_schema, requested_memory
from app.file_handling.artifacts import apply_artifact_schema
from app.llm.base import LLMProviderError
from app.tools.registry import ToolRegistry
from test_agent import FakeProvider, final


@pytest.fixture
def store():
    url = os.getenv("CHAT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CHAT_TEST_DATABASE_URL to a disposable Postgres database.")

    def connect():
        return psycopg.connect(url, connect_timeout=5, prepare_threshold=None)

    with connect() as conn:
        apply_chat_memory_schema(conn)
    return ChatMemory(connect)


def test_memory_context_keeps_prior_text_on_an_image_turn():
    provider = FakeProvider([final("The chart shows a rise.")])
    agent = Agent(provider, ToolRegistry(), "system", image_urls=("image",))
    agent.run(
        "How does this compare?",
        history=[{"role": "user", "content": "The report is Cedar."}],
        memory_context={"summary": "The prior chart showed a drop.", "saved_memories": ["Use INR."]},
    )
    system, memory, prior, current = provider.calls[0]["messages"]
    assert "background data" in system["content"]
    assert json.loads(memory["content"])["saved_memories"] == ["Use INR."]
    assert prior["content"] == "The report is Cedar."
    assert current["content"][1] == {"type": "image_url", "image_url": {"url": "image"}}
    assert requested_memory("Remember that I prefer INR.") == "I prefer INR."
    assert requested_memory("Do you remember the chart?") is None


def test_transcript_and_summary_use_completed_turns_in_order(store):
    owner, chat_id, first_id = str(uuid4()), uuid4(), uuid4()
    pending = store.begin(owner, chat_id, first_id, "The report is Cedar.")
    with pytest.raises(TurnConflict, match="in progress"):
        store.begin(owner, chat_id, uuid4(), "Overlapping request")
    store.finish(pending, "The report is Cedar.", "Understood.", None)
    with pytest.raises(TurnConflict, match="already saved"):
        store.begin(owner, chat_id, first_id, "Duplicate request")

    abandoned = store.begin(owner, chat_id, uuid4(), "Abandoned question")
    store.release(abandoned)
    for number in range(2, 9):
        question = f"Question {number}"
        current = store.begin(owner, chat_id, uuid4(), question)
        assert store.finish(current, question, f"Answer {number}", None) == (number == 8)

    bad_summary = FakeProvider([final("")])
    store.compact(owner, chat_id, bad_summary)
    current = store.begin(owner, chat_id, uuid4(), "Which report?")
    assert not current.summary
    assert len(current.history) == 16
    store.release(current)

    summary = FakeProvider([final("The report is Cedar.")])
    store.compact(owner, chat_id, summary)
    payload = json.loads(summary.calls[0]["messages"][1]["content"])
    assert [turn["user"] for turn in payload["turns"]] == [
        "The report is Cedar.", "Question 2", "Question 3", "Question 4",
    ]
    current = store.begin(owner, chat_id, uuid4(), "Which report?")
    assert current.summary == "The report is Cedar."
    assert [message["content"] for message in current.history[::2]] == [
        "Question 5", "Question 6", "Question 7", "Question 8",
    ]
    store.release(current)
    newest = store.transcript(owner, chat_id, 2, None)
    older = store.transcript(owner, chat_id, 2, newest["next_before"])
    assert [message["content"] for message in newest["messages"][::2]] == ["Question 7", "Question 8"]
    assert [message["content"] for message in older["messages"][::2]] == ["Question 5", "Question 6"]
    assert store.transcript(str(uuid4()), chat_id, 20, None)["messages"] == []


def test_chat_endpoints_resume_and_manage_cross_chat_memory(store, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    from app import main

    def user_id(authorization):
        if authorization is None:
            raise HTTPException(401, "Sign in.")
        return authorization.credentials

    provider = FakeProvider([
        final("Portfolio answer."), final("Follow-up."), final("Revised answer."),
        final("No saved preference."),
    ])
    monkeypatch.setattr(main, "provider", provider)
    monkeypatch.setattr(
        main, "neon", SimpleNamespace(chat_memory=store, user_id=user_id, artifacts=object()),
    )
    alice = {"Authorization": f"Bearer {uuid4()}"}
    bob = {"Authorization": f"Bearer {uuid4()}"}
    source = str(uuid4())
    chat = str(uuid4())
    with TestClient(main.app) as client:
        saved = client.post("/chat/stream", headers=alice, json={
            "chat_id": source, "turn_id": str(uuid4()),
            "question": "/remember I prefer INR in portfolio summaries",
        })
        assert json.loads(saved.text.splitlines()[-1])["answer"] == "Saved to your memories."
        assert not provider.calls
        assert client.get("/memories").status_code == 401
        assert client.get("/memories", headers=bob).json() == []
        assert client.get(f"/chats/{source}/messages", headers=bob).json()["messages"] == []

        first = client.post("/chat", headers=alice, json={
            "chat_id": chat, "turn_id": str(uuid4()), "question": "Summarize my portfolio",
            "history": [{"role": "user", "content": "Spoofed browser history"}],
        })
        assert first.status_code == 200
        messages = provider.calls[-1]["messages"]
        assert "INR" in messages[1]["content"]
        assert not any(message["content"] == "Spoofed browser history" for message in messages)

        followup = client.post("/chat/stream", headers=alice, json={
            "chat_id": chat, "turn_id": str(uuid4()), "question": "What did you just say?",
        })
        assert json.loads(followup.text.splitlines()[-1])["type"] == "final"
        assert any(message["content"] == "Portfolio answer." for message in provider.calls[-1]["messages"])
        assert len(client.get(f"/chats/{chat}/messages", headers=alice).json()["messages"]) == 4
        assert [entry["id"] for entry in client.get("/chats", headers=alice).json()] == [chat, source]

        memory, = client.get("/memories", headers=alice).json()
        path = f"/memories/{memory['id']}"
        assert memory["source_chat_id"] == source
        assert client.delete(path, headers=bob).status_code == 404
        assert client.put(path, headers=alice, json={"content": "Use percentages for portfolio summaries"}).status_code == 204
        revised = client.post("/chat", headers=alice, json={
            "chat_id": str(uuid4()), "turn_id": str(uuid4()), "question": "Portfolio summary",
        })
        assert revised.status_code == 200
        assert "percentages" in provider.calls[-1]["messages"][1]["content"]
        assert client.delete(path, headers=alice).status_code == 204
        assert client.get("/memories", headers=alice).json() == []
        still_saved = client.get(f"/chats/{source}/messages", headers=alice).json()["messages"]
        assert len(still_saved) == 2
        after_forgetting = client.post("/chat", headers=alice, json={
            "chat_id": source, "turn_id": str(uuid4()), "question": "Portfolio summary",
        })
        assert after_forgetting.status_code == 200
        assert len(provider.calls[-1]["messages"]) == 2


def test_failed_reply_releases_reservation_without_saving(store, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    from app import main

    class TimedOut(FakeProvider):
        def chat(self, messages, tools=None, *, tool_choice=None):
            raise LLMProviderError("Timed out", status_code=504, kind="timeout")

    monkeypatch.setattr(main, "provider", TimedOut([]))
    monkeypatch.setattr(main, "neon", SimpleNamespace(
        chat_memory=store, user_id=lambda auth: auth.credentials, artifacts=object(),
    ))
    owner, chat, turn = str(uuid4()), str(uuid4()), str(uuid4())
    headers = {"Authorization": f"Bearer {owner}"}
    payload = {"chat_id": chat, "turn_id": turn, "question": "Hello from a new chat"}
    with TestClient(main.app) as client:
        failed = client.post("/chat/stream", headers=headers, json=payload)
        assert json.loads(failed.text.splitlines()[-1])["status_code"] == 504
        assert client.get("/chats", headers=headers).json() == []
        monkeypatch.setattr(main, "provider", FakeProvider([final("Recovered.")]))
        assert client.post("/chat", headers=headers, json=payload).status_code == 200
        assert len(client.get(f"/chats/{chat}/messages", headers=headers).json()["messages"]) == 2


def test_transcript_restores_citations_and_downloadable_files(store):
    owner, chat = str(uuid4()), uuid4()
    file_id = uuid4()
    with store._connect() as conn:
        apply_artifact_schema(conn)
        conn.execute(
            """
            INSERT INTO public.z_profiler_files
                (owner_id, id, filename, content_type, size_bytes, origin, object_key, checksum_sha256)
            VALUES (%s, %s, 'result.txt', 'text/plain', 3, 'agent', %s, %s)
            """,
            (owner, file_id, str(uuid4()), "0" * 64),
        )
    pending = store.begin(owner, chat, uuid4(), "Search the web")
    citation = {"id": "W1", "url": "https://example.org", "title": "Example", "excerpt": "A source."}
    store.finish(
        pending, "Search the web", "A cited answer [W1]", None,
        web_citations=[citation], output_ids=[file_id],
    )
    _, reply = store.transcript(owner, chat, 20, None)["messages"]
    assert reply["citations"] == [citation]
    assert reply["files"][0]["id"] == file_id


def test_redo_replaces_the_latest_reply_and_keeps_the_turn_id(store):
    owner, chat, first_id, latest_id = str(uuid4()), uuid4(), uuid4(), uuid4()
    first = store.begin(owner, chat, first_id, "First question")
    store.finish(first, "First question", "Original context", None)
    latest = store.begin(owner, chat, latest_id, "Latest question")
    store.finish(latest, "Latest question", "Old answer", None)

    with pytest.raises(TurnConflict, match="latest"):
        store.begin(owner, chat, first_id, "First question", redo=True)
    redo = store.begin(owner, chat, latest_id, "Latest question", redo=True)
    assert [message["content"] for message in redo.history] == ["First question", "Original context"]
    store.finish(redo, "Latest question", "New answer", None)
    transcript = store.transcript(owner, chat, 20, None)["messages"]
    assert len(transcript) == 4
    assert transcript[-1]["id"] == f"{latest_id}:assistant"
    assert transcript[-1]["content"] == "New answer"


def test_save_error_preserves_completed_stream_reply(store, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    from app import main

    def fail_to_save(*args, **kwargs):
        raise psycopg.OperationalError("Database unavailable")

    monkeypatch.setattr(store, "finish", fail_to_save)
    monkeypatch.setattr(main, "provider", FakeProvider([final("Completed answer.")]))
    monkeypatch.setattr(main, "neon", SimpleNamespace(
        chat_memory=store, user_id=lambda auth: auth.credentials, artifacts=object(),
    ))
    with TestClient(main.app) as client:
        reply = client.post(
            "/chat/stream",
            headers={"Authorization": f"Bearer {uuid4()}"},
            json={"chat_id": str(uuid4()), "turn_id": str(uuid4()), "question": "Write some code"},
        )
    event = json.loads(reply.text.splitlines()[-1])
    assert event["type"] == "final"
    assert event["answer"] == "Completed answer."
    assert event["save_warning"]
