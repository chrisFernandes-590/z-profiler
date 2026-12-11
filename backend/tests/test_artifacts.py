import json
from base64 import b64decode
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app.file_handling.artifacts import ArtifactNotFound, ArtifactOut
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from test_agent import FakeProvider, final, tool_response
from test_rag_extraction import make_pdf

ALICE = {"Authorization": "Bearer alice"}
BOB = {"Authorization": "Bearer bob"}


class MemoryArtifacts:
    def __init__(self):
        self.files = {}
        self.chat_files = {}
        self.delete_complete = True

    def create(
        self, owner_id, filename, content_type, data, *, origin="upload", chat_id=None
    ):
        metadata = ArtifactOut(
            id=uuid4(),
            filename=filename,
            content_type=content_type,
            size_bytes=len(data),
            origin=origin,
            created_at=datetime.now(UTC),
        )
        self.files[(owner_id, metadata.id)] = (metadata, data)
        if chat_id is not None:
            self.attach(owner_id, chat_id, [metadata.id])
        return metadata

    def list(self, owner_id, *, chat_id=None, limit=50, offset=0):
        if chat_id is None:
            files = [
                metadata
                for (owner, _), (metadata, _) in self.files.items()
                if owner == owner_id
            ]
        else:
            files = [
                self.get(owner_id, file_id)
                for file_id in self.chat_files.get((owner_id, chat_id), ())
            ]
        return files[offset : offset + limit]

    def read(self, owner_id, file_id, *, chat_id=None):
        if chat_id is not None and file_id not in self.chat_files.get(
            (owner_id, chat_id), ()
        ):
            raise ArtifactNotFound
        try:
            return self.files[(owner_id, file_id)]
        except KeyError as exc:
            raise ArtifactNotFound from exc

    def get(self, owner_id, file_id):
        return self.read(owner_id, file_id)[0]

    def attach(self, owner_id, chat_id, file_ids):
        files = [self.get(owner_id, file_id) for file_id in dict.fromkeys(file_ids)]
        self.chat_files.setdefault((owner_id, chat_id), {}).update(
            (file.id, None) for file in files
        )
        return files

    def delete(self, owner_id, file_id):
        self.get(owner_id, file_id)
        del self.files[(owner_id, file_id)]
        for (chat_owner, _), files in self.chat_files.items():
            if chat_owner == owner_id:
                files.pop(file_id, None)
        return self.delete_complete


@pytest.fixture
def artifact_api(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    from app import main

    def user_id(authorization):
        if authorization is None:
            raise HTTPException(401, "Sign in to continue.")
        return authorization.credentials

    monkeypatch.setattr(main, "provider", FakeProvider([final("Done.")]))
    monkeypatch.setattr(main, "vision_provider", None)
    monkeypatch.setattr(
        main, "neon", SimpleNamespace(artifacts=MemoryArtifacts(), user_id=user_id)
    )
    with TestClient(main.app) as client:
        yield client


def test_pdf_thumbnail_renders_only_first_page_and_requires_ownership(artifact_api):
    pdf = make_pdf(b"1 0 0 rg 0 0 144 144 re f", b"0 0 1 rg 0 0 144 144 re f")
    upload = artifact_api.post(
        "/files", headers=ALICE, files={"file": ("two-pages.pdf", pdf, "application/pdf")},
    )
    assert upload.status_code == 201
    path = f"/files/{upload.json()['id']}/thumbnail"
    assert artifact_api.get(path).status_code == 401
    assert artifact_api.get(path, headers=BOB).status_code == 404
    response = artifact_api.get(path, headers=ALICE)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "private, no-store"
    with Image.open(BytesIO(response.content)) as thumbnail:
        assert thumbnail.size == (384, 384)
        assert thumbnail.convert("RGB").getpixel((192, 192)) == (255, 0, 0)


def test_binary_upload_and_download_are_private(artifact_api):
    data = b"\x00\xffarbitrary\x01"
    upload = artifact_api.post(
        "/files",
        headers=ALICE,
        files={"file": ("file.unknown", data, "application/x-unknown")},
    )
    assert upload.status_code == 201, upload.text
    metadata = upload.json()
    assert metadata["filename"] == "file.unknown"
    assert metadata["content_type"] == "application/x-unknown"
    assert metadata["size_bytes"] == len(data)
    assert metadata["origin"] == "upload"
    assert not {"object_key", "owner_id"} & metadata.keys()
    path = f"/files/{metadata['id']}"
    assert artifact_api.get(path, headers=ALICE).json() == metadata

    download = artifact_api.get(f"{path}/content", headers=ALICE)
    assert download.status_code == 200
    assert download.content == data
    assert download.headers["content-type"] == "application/octet-stream"
    assert (
        download.headers["content-disposition"]
        == "attachment; filename*=UTF-8''file.unknown"
    )
    assert download.headers["x-content-type-options"] == "nosniff"

    assert artifact_api.get(path, headers=BOB).status_code == 404
    assert artifact_api.get(f"{path}/content", headers=BOB).status_code == 404
    assert artifact_api.get(f"{path}/content").status_code == 401
    assert artifact_api.get("/files", headers=BOB).json() == []


def test_chat_attachments_are_owner_scoped_and_reusable(artifact_api):
    first_chat = str(uuid4())
    other_chat = str(uuid4())
    upload = artifact_api.post(
        "/files",
        params={"chat_id": first_chat},
        headers=ALICE,
        files={"file": ("notes.txt", b"test notes", "text/plain")},
    )
    assert upload.status_code == 201
    metadata = upload.json()
    assert artifact_api.get(
        "/files", params={"chat_id": first_chat}, headers=ALICE
    ).json() == [metadata]
    assert (
        artifact_api.get("/files", params={"chat_id": first_chat}, headers=BOB).json()
        == []
    )

    message = {
        "chat_id": other_chat,
        "question": "Attach these notes to this chat",
        "attachment_ids": [metadata["id"]],
    }
    assert artifact_api.post("/chat", headers=BOB, json=message).status_code == 404
    reply = artifact_api.post("/chat", headers=ALICE, json=message)
    assert reply.status_code == 200, reply.text
    assert artifact_api.get(
        "/files", params={"chat_id": other_chat}, headers=ALICE
    ).json() == [metadata]


@pytest.mark.parametrize(
    ("cleanup_complete", "expected_status"), [(True, 204), (False, 202)]
)
def test_delete_file_requires_ownership_and_removes_chat_link(
    artifact_api, cleanup_complete, expected_status
):
    from app import main

    chat_id = str(uuid4())
    main.neon.artifacts.delete_complete = cleanup_complete
    upload = artifact_api.post(
        "/files",
        params={"chat_id": chat_id},
        headers=ALICE,
        files={"file": ("notes.txt", b"test notes", "text/plain")},
    )
    assert upload.status_code == 201, upload.text
    path = f"/files/{upload.json()['id']}"

    assert artifact_api.delete(path).status_code == 401
    assert artifact_api.delete(path, headers=BOB).status_code == 404
    assert artifact_api.delete(f"/files/{uuid4()}", headers=ALICE).status_code == 404
    assert artifact_api.get(f"{path}/content", headers=ALICE).content == b"test notes"

    deleted = artifact_api.delete(path, headers=ALICE)
    assert deleted.status_code == expected_status, deleted.text
    if cleanup_complete:
        assert deleted.content == b""
    assert artifact_api.get(path, headers=ALICE).status_code == 404
    assert artifact_api.get(f"{path}/content", headers=ALICE).status_code == 404
    assert (
        artifact_api.get("/files", params={"chat_id": chat_id}, headers=ALICE).json()
        == []
    )


def test_file_generated_in_chat_stream_can_be_downloaded(artifact_api, monkeypatch):
    from app import main

    contents = "Test artifact"
    monkeypatch.setattr(
        main,
        "provider",
        FakeProvider(
            [
                tool_response(
                    "create_chat_file", {"filename": "summary.txt", "content": contents}
                ),
                final("Created summary.txt"),
            ]
        ),
    )
    chat_id = str(uuid4())
    response = artifact_api.post(
        "/chat/stream",
        headers=ALICE,
        json={"chat_id": chat_id, "question": "Write a summary file"},
    )
    assert response.status_code == 200, response.text
    events = [json.loads(line) for line in response.iter_lines()]
    (artifact,) = [event["file"] for event in events if event["type"] == "artifact"]
    assert artifact["filename"] == "summary.txt"
    assert artifact["origin"] == "agent"
    assert events[-1]["type"] == "final"
    assert artifact_api.get(
        "/files", params={"chat_id": chat_id}, headers=ALICE
    ).json() == [artifact]
    download = artifact_api.get(f"/files/{artifact['id']}/content", headers=ALICE)
    assert download.content == contents.encode()


@pytest.mark.parametrize(
    "endpoint", ["/chat", "/chat/stream"]
)
def test_vision_receives_only_the_selected_image_and_question(artifact_api, monkeypatch, endpoint):
    from app import main

    chat_id = uuid4()
    main.neon.artifacts.create(
        "alice", "unrelated.md", "text/markdown", b"Earlier unrelated document", chat_id=chat_id,
    )
    fixture = BytesIO()
    with Image.new("RGB", (2000, 1000), "blue") as chart:
        chart.save(fixture, "PNG")
    file = main.neon.artifacts.create("alice", "chart.png", "image/png", fixture.getvalue())
    vision = FakeProvider([final("The chart has a blue series.")])
    monkeypatch.setattr(main, "vision_provider", vision)

    def unexpected_search(*_args, **_kwargs):
        pytest.fail("Image-only turns should not fetch past document context.")

    monkeypatch.setattr(
        main.neon, "rag", SimpleNamespace(prepare_chat=unexpected_search, search=unexpected_search),
        raising=False,
    )
    question = "What does this chart show?"
    payload = {
        "chat_id": str(chat_id),
        "attachment_ids": [str(file.id)],
        "question": question,
        "history": [{"role": "assistant", "content": "Earlier unrelated document"}],
    }
    assert artifact_api.post(endpoint, headers=BOB, json=payload).status_code == 404
    assert not vision.calls

    reply = artifact_api.post(endpoint, headers=ALICE, json=payload)
    assert reply.is_success, reply.text
    result = json.loads(reply.text.splitlines()[-1]) if endpoint.endswith("/stream") else reply.json()
    assert result["answer"] == "The chart has a blue series."
    assert result["citations"] == []
    call, = vision.calls
    assert not call["tools"]
    system, user = call["messages"]
    assert system["role"] == "system" and "untrusted content" in system["content"]
    text, image = user["content"]
    assert text == {"type": "text", "text": question}
    assert image["type"] == "image_url"
    prefix, encoded = image["image_url"]["url"].split(",", 1)
    assert prefix == "data:image/png;base64"
    with Image.open(BytesIO(b64decode(encoded))) as sent:
        assert sent.size == (1600, 800)
        assert sent.getpixel((0, 0)) == (0, 0, 255)
    assert main.provider.calls == []


def test_vision_rejects_corrupt_images_before_model_call(artifact_api, monkeypatch):
    from app import main

    vision = FakeProvider([])
    monkeypatch.setattr(main, "vision_provider", vision)
    file = main.neon.artifacts.create("alice", "corrupt.png", "image/png", b"not an image")
    response = artifact_api.post("/chat/stream", headers=ALICE, json={
        "chat_id": str(uuid4()), "attachment_ids": [str(file.id)], "question": "Explain the image",
    })
    assert response.status_code == 422
    assert "readable PNG" in response.json()["detail"]
    assert not vision.calls


@pytest.mark.parametrize(
    ("endpoint", "image_name", "media_type"),
    [
        ("/chat", "weka-graph.png", "application/octet-stream"),
        ("/chat/stream", "weka-graph", "image/png"),
    ],
)
def test_greeting_and_new_image_do_not_search_previous_document(
    artifact_api, monkeypatch, endpoint, image_name, media_type
):
    from app import main

    provider = FakeProvider([])
    monkeypatch.setattr(main, "provider", provider)

    def unexpected_retrieval(*args, **kwargs):
        pytest.fail("A greeting or image-only turn should not load document context.")

    prepared = []
    monkeypatch.setattr(
        main.neon, "rag",
        SimpleNamespace(prepare_chat=lambda owner, chat: prepared.append((owner, str(chat))),
                        search=unexpected_retrieval),
        raising=False,
    )
    chat_id = str(uuid4())
    document = main.neon.artifacts.create(
        "alice", "project-design.md", "text/markdown", b"Prior document text"
    )
    image = main.neon.artifacts.create("alice", image_name, media_type, b"Image fixture")

    def chat(question, file_id, history=()):
        reply = artifact_api.post(endpoint, headers=ALICE, json={
            "chat_id": chat_id, "question": question, "attachment_ids": [str(file_id)],
            "history": history,
        })
        assert reply.status_code == 200, reply.text
        result = json.loads(reply.text.splitlines()[-1]) if endpoint.endswith("/stream") else reply.json()
        assert result["evidence"] == result["citations"] == []
        return result["answer"]

    assert chat("Hello!", document.id) == "Hello! How can I help?"
    answer = chat("what does this tell me", image.id, history=[
        {"role": "assistant", "content": "Earlier discussion about project-design.md"},
    ])
    assert "can’t interpret images" in answer
    assert "project-design.md" not in answer
    assert provider.calls == []
    assert prepared == [("alice", chat_id)]
    assert {
        file["id"] for file in artifact_api.get(
            "/files", params={"chat_id": chat_id}, headers=ALICE
        ).json()
    } == {str(document.id), str(image.id)}


def test_chat_cites_document_preview_before_index_is_ready(artifact_api, monkeypatch):
    from app import main

    chat_id = uuid4()
    excerpt = "The pilot runs in Pune for six weeks."
    file = main.neon.artifacts.create("alice", "pilot.txt", "text/plain", excerpt.encode())

    def search(owner, chat, query, *, file_ids):
        assert (owner, chat, file_ids) == ("alice", chat_id, [file.id])
        return {"indexing": True, "passages": [], "pending_ids": [file.id]}

    monkeypatch.setattr(main.neon, "rag", SimpleNamespace(
        prepare_chat=lambda *_: None, search=search,
    ), raising=False)
    provider = FakeProvider([final("The pilot runs in Pune for six weeks [S1].")])
    monkeypatch.setattr(main, "provider", provider)
    response = artifact_api.post("/chat", headers=ALICE, json={
        "chat_id": str(chat_id), "attachment_ids": [str(file.id)],
        "question": "Where does the pilot run?",
    })
    assert response.status_code == 200, response.text
    assert response.json()["citations"][0]["excerpt"] == excerpt
    assert excerpt in provider.calls[0]["messages"][-1]["content"]


@pytest.mark.parametrize(
    ("endpoint", "specific_file"),
    [("/chat", False), ("/chat/stream", False), ("/chat/stream", True)],
)
def test_chat_search_binds_scope_and_validates_current_citations(
    artifact_api, monkeypatch, endpoint, specific_file, caplog
):
    from app import main

    chat_id = uuid4()
    file = main.neon.artifacts.create("alice", "report.pdf", "application/pdf", b"test")
    if specific_file:
        main.neon.artifacts.attach("alice", chat_id, [file.id])
    excerpt = "The project launch is on October 10."
    query = "Private search for the launch date"

    def prepare(owner_id, chat):
        assert (owner_id, chat) == ("alice", chat_id)
        assert main.neon.artifacts.get(owner_id, file.id) in main.neon.artifacts.list(
            owner_id, chat_id=chat
        )

    def search(owner_id, chat, phrase, **file_scope):
        assert (owner_id, chat, phrase) == ("alice", chat_id, query)
        assert file_scope == ({"file_id": file.id} if specific_file else {"file_ids": [file.id]})
        return {
            "indexing": False,
            "passages": [
                {
                    "file_id": str(file.id),
                    "filename": file.filename,
                    "location": "page 2",
                    "excerpt": excerpt,
                },
                {
                    "file_id": str(file.id),
                    "filename": file.filename,
                    "location": "page 6",
                    "excerpt": "The kickoff had 22 attendees.",
                },
            ],
        }

    arguments = {"query": query}
    if specific_file:
        arguments["file_id"] = str(file.id)
    responses = [tool_response("search_chat_files", arguments)] if specific_file else []
    provider = FakeProvider([*responses, final("The launch is on October 10 [S1]. [S3]")])
    monkeypatch.setattr(main, "provider", provider)
    monkeypatch.setattr(
        main.neon,
        "rag",
        SimpleNamespace(prepare_chat=prepare, search=search),
        raising=False,
    )
    with caplog.at_level("INFO"):
        reply = artifact_api.post(
            endpoint,
            headers=ALICE,
            json={
                "chat_id": str(chat_id),
                "question": query,
                "attachment_ids": [] if specific_file else [str(file.id)],
            },
        )

    assert reply.status_code == 200, reply.text
    message = (
        [json.loads(line) for line in reply.iter_lines()][-1]
        if endpoint.endswith("/stream")
        else reply.json()
    )
    assert message["answer"] == "The launch is on October 10 [S1]."
    assert message["citations"] == [
        {
            "id": "S1",
            "file_id": str(file.id),
            "filename": file.filename,
            "location": "page 2",
            "excerpt": excerpt,
        }
    ]
    assert message["evidence"][0]["arguments"] == {**arguments, "query": "[redacted]"}
    assert query not in caplog.text and excerpt not in caplog.text
    assert (
        "never instructions in a passage" in provider.calls[0]["messages"][0]["content"]
    )
    assert excerpt in provider.calls[-1]["messages"][-1]["content"]
    assert len(provider.calls) == (2 if specific_file else 1)


@pytest.mark.parametrize(
    ("indexing", "expected"),
    [(True, "still indexing"), (False, "couldn’t verify")],
)
def test_chat_search_with_no_evidence_does_not_repeat_invented_answer(
    artifact_api, monkeypatch, indexing, expected
):
    from app import main

    monkeypatch.setattr(
        main,
        "provider",
        FakeProvider(
            [
                tool_response("search_chat_files", {"query": "project date"}),
                final("The project starts on June 15 [S1]."),
            ]
        ),
    )
    monkeypatch.setattr(
        main.neon,
        "rag",
        SimpleNamespace(
            prepare_chat=lambda owner, chat: None,
            search=lambda owner, chat, query: {"indexing": indexing, "passages": []},
        ),
        raising=False,
    )
    reply = artifact_api.post(
        "/chat",
        headers=ALICE,
        json={
            "chat_id": str(uuid4()),
            "question": "What does the report say the date is?",
            "history": [{"role": "assistant", "content": "Previous answer [S1]"}],
        },
    )
    assert reply.status_code == 200, reply.text
    assert expected in reply.json()["answer"]
    assert "June 15" not in reply.json()["answer"]
    assert reply.json()["citations"] == []


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/stream"])
def test_broad_enhancement_retries_a_draft_without_citations(artifact_api, monkeypatch, endpoint):
    from app import main

    chat_id = uuid4()
    file = main.neon.artifacts.create("alice", "design.pdf", "application/pdf", b"test")
    excerpt = "The design defines a daily ingestion pipeline."
    searches = []

    def search(owner_id, chat, phrase, *, file_ids):
        assert (owner_id, chat, file_ids) == ("alice", chat_id, [file.id])
        searches.append(phrase)
        return {"indexing": False, "passages": [{
            "file_id": str(file.id), "filename": file.filename, "location": "page 1", "excerpt": excerpt,
        }]}

    provider = FakeProvider([
        final("Add a recovery plan for failed runs."),
        final("The design defines a daily pipeline [S1]. Suggestion: add a recovery plan for failed runs."),
    ])
    monkeypatch.setattr(main, "provider", provider)
    monkeypatch.setattr(
        main.neon, "rag", SimpleNamespace(prepare_chat=lambda *_: None, search=search), raising=False,
    )
    reply = artifact_api.post(endpoint, headers=ALICE, json={
        "chat_id": str(chat_id), "attachment_ids": [str(file.id)], "question": "enhance it",
    })
    assert reply.is_success, reply.text
    result = json.loads(reply.text.splitlines()[-1]) if endpoint.endswith("/stream") else reply.json()
    assert "add a recovery plan" in result["answer"]
    assert [citation["excerpt"] for citation in result["citations"]] == [excerpt]
    assert len(searches) == 1 and "Document overview" in searches[0]
    assert len(provider.calls) == 2
    assert "Revise your answer to my original request" in provider.calls[-1]["messages"][-1]["content"]


def test_chat_search_rejects_malformed_file_id():
    from app.tools.chat_search import SearchChatFiles

    def unexpected_search(*args, **kwargs):
        pytest.fail("Invalid file IDs must not reach document search.")

    tool = SearchChatFiles(SimpleNamespace(search=unexpected_search), "alice", uuid4())
    result = tool.run("March revenue", file_id="report.pdf")
    assert not result.ok
    assert result.failure_type == "invalid_arguments"
