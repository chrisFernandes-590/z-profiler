import json
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.file_handling.artifacts import ArtifactNotFound, ArtifactOut
from test_agent import FakeProvider, final, tool_response

ALICE = {"Authorization": "Bearer alice"}
BOB = {"Authorization": "Bearer bob"}


class MemoryArtifacts:
    def __init__(self):
        self.files = {}
        self.chat_files = {}

    def create(self, owner_id, filename, content_type, data, *, origin="upload", chat_id=None):
        metadata = ArtifactOut(
            id=uuid4(),
            filename=filename,
            content_type=content_type,
            size_bytes=len(data),
            origin=origin,
            created_at=datetime.now(timezone.utc),
        )
        self.files[(owner_id, metadata.id)] = (metadata, data)
        if chat_id is not None:
            self.attach(owner_id, chat_id, [metadata.id])
        return metadata

    def list(self, owner_id, *, chat_id=None, limit=50, offset=0):
        if chat_id is None:
            files = [metadata for (owner, _), (metadata, _) in self.files.items() if owner == owner_id]
        else:
            files = [
                self.get(owner_id, file_id)
                for file_id in self.chat_files.get((owner_id, chat_id), ())
            ]
        return files[offset:offset + limit]

    def read(self, owner_id, file_id, *, chat_id=None):
        if chat_id is not None and file_id not in self.chat_files.get((owner_id, chat_id), ()):
            raise ArtifactNotFound
        try:
            return self.files[(owner_id, file_id)]
        except KeyError as exc:
            raise ArtifactNotFound from exc

    def get(self, owner_id, file_id):
        return self.read(owner_id, file_id)[0]

    def attach(self, owner_id, chat_id, file_ids):
        files = [self.get(owner_id, file_id) for file_id in dict.fromkeys(file_ids)]
        self.chat_files.setdefault((owner_id, chat_id), {}).update((file.id, None) for file in files)
        return files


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
    monkeypatch.setattr(
        main, "neon", SimpleNamespace(artifacts=MemoryArtifacts(), user_id=user_id)
    )
    with TestClient(main.app) as client:
        yield client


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
    assert download.headers["content-disposition"] == "attachment; filename*=UTF-8''file.unknown"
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
    assert artifact_api.get("/files", params={"chat_id": first_chat}, headers=ALICE).json() == [metadata]
    assert artifact_api.get("/files", params={"chat_id": first_chat}, headers=BOB).json() == []

    message = {
        "chat_id": other_chat,
        "question": "Attach these notes to this chat",
        "attachment_ids": [metadata["id"]],
    }
    assert artifact_api.post("/chat", headers=BOB, json=message).status_code == 404
    reply = artifact_api.post("/chat", headers=ALICE, json=message)
    assert reply.status_code == 200, reply.text
    assert artifact_api.get("/files", params={"chat_id": other_chat}, headers=ALICE).json() == [metadata]


def test_file_generated_in_chat_stream_can_be_downloaded(artifact_api, monkeypatch):
    from app import main

    contents = "Test artifact"
    monkeypatch.setattr(main, "provider", FakeProvider([
        tool_response("create_chat_file", {"filename": "summary.txt", "content": contents}),
        final("Created summary.txt"),
    ]))
    chat_id = str(uuid4())
    response = artifact_api.post(
        "/chat/stream", headers=ALICE, json={"chat_id": chat_id, "question": "Write a summary file"}
    )
    assert response.status_code == 200, response.text
    events = [json.loads(line) for line in response.iter_lines()]
    artifact, = [event["file"] for event in events if event["type"] == "artifact"]
    assert artifact["filename"] == "summary.txt"
    assert artifact["origin"] == "agent"
    assert events[-1]["type"] == "final"
    assert artifact_api.get("/files", params={"chat_id": chat_id}, headers=ALICE).json() == [artifact]
    download = artifact_api.get(f"/files/{artifact['id']}/content", headers=ALICE)
    assert download.content == contents.encode()
