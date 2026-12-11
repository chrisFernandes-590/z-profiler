"""Run against an isolated PostgreSQL database with pgvector via RAG_TEST_DATABASE_URL."""

import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg
import pytest
from app.file_handling.artifacts import (
    ArtifactNotFound,
    ArtifactService,
    ArtifactUnavailable,
    apply_artifact_schema,
)
from app.rag import embeddings, extraction, service
from app.rag.service import RagService, apply_rag_schema
from botocore.exceptions import BotoCoreError


class MemoryObjects:
    def __init__(self):
        self.objects = {}
        self.fail_upload = False
        self.fail_delete = False

    def put_bytes(self, key, data, *, content_type):
        if self.fail_upload:
            raise BotoCoreError()
        self.objects[key] = data

    def get_bytes(self, key, *, max_bytes):
        return self.objects[key]

    def delete_bytes(self, key):
        if self.fail_delete:
            raise BotoCoreError()
        self.objects.pop(key, None)


@pytest.fixture
def store(monkeypatch):
    url = os.getenv("RAG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set RAG_TEST_DATABASE_URL to an isolated database with pgvector.")

    def connect():
        return psycopg.connect(url, connect_timeout=5, prepare_threshold=None)

    with connect() as conn:
        apply_artifact_schema(conn)
        apply_rag_schema(conn)
    monkeypatch.setattr(service, "INDEX_VERSION", uuid4().int % 1_000_000_000 + 1)
    # Equal vectors let the exact keyword match break the tie deterministically.
    monkeypatch.setattr(
        embeddings, "embed", lambda texts: [[1.0] + [0.0] * 383 for _ in texts]
    )
    monkeypatch.setattr(
        extraction,
        "extract_document",
        lambda name, data: SimpleNamespace(
            passages=[SimpleNamespace(location="line 1", text=data.decode())],
            partial=False,
        ),
    )
    return connect, MemoryObjects()


def test_document_indexing_recovers_and_search_is_scoped(store):
    connect, objects = store
    owner, other_owner = str(uuid4()), str(uuid4())
    chat = uuid4()
    original_index = RagService(connect)
    artifacts = ArtifactService(connect, objects, original_index)
    file = artifacts.create(
        owner, "notes.txt", "text/plain", b"ZENX42.NS has a five-year lock-in."
    )
    distractor = artifacts.create(
        owner, "other.txt", "text/plain", b"A generic note about funds."
    )
    assert artifacts.get(owner, file.id).index_status is None
    assert original_index._claim() == (None, None)
    artifacts.attach(owner, chat, [file.id, distractor.id])
    original_index.prepare_chat(owner, chat)
    assert artifacts.get(owner, file.id).index_status == "indexing"
    pending = original_index.search(owner, chat, "ZENX42.NS")
    assert pending["passages"] == []
    assert pending["indexing"] is True
    assert set(pending["pending_ids"]) == {file.id, distractor.id}

    abandoned, _ = original_index._claim()
    with connect() as conn:
        conn.execute(
            """
            UPDATE public.z_profiler_rag_jobs SET available_at = CURRENT_TIMESTAMP - interval '1 day'
            WHERE owner_id = %s AND file_id = %s
            """,
            (owner, abandoned["file_id"]),
        )
    restarted_index = RagService(connect)
    replacement, _ = restarted_index._claim()
    assert replacement["file_id"] == abandoned["file_id"]
    assert replacement["claim_token"] != abandoned["claim_token"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        restarted_index._process(pool, artifacts.read, replacement)
        original_index._process(pool, artifacts.read, abandoned)
        next_job, _ = restarted_index._claim()
        restarted_index._process(pool, artifacts.read, next_job)

    results = restarted_index.search(owner, chat, "What is ZENX42.NS?")
    assert results == {
        "indexing": False,
        "passages": [
            {
                "file_id": str(file.id),
                "filename": "notes.txt",
                "location": "line 1",
                "excerpt": "ZENX42.NS has a five-year lock-in.",
            },
            {
                "file_id": str(distractor.id),
                "filename": "other.txt",
                "location": "line 1",
                "excerpt": "A generic note about funds.",
            },
        ],
    }
    assert artifacts.get(owner, file.id).index_status == "ready"
    assert restarted_index.search(other_owner, chat, "ZENX42.NS")["passages"] == []
    assert (
        restarted_index.search(owner, uuid4(), "ZENX42.NS", file_id=file.id)["passages"]
        == []
    )
    scoped = restarted_index.search(owner, chat, "funds", file_id=file.id)
    assert [passage["file_id"] for passage in scoped["passages"]] == [str(file.id)]
    selected = restarted_index.search(owner, chat, "funds", file_ids=[file.id, uuid4()])
    assert selected == scoped


def test_index_job_shares_upload_transaction_and_backfill_is_idempotent(store):
    connect, objects = store
    owner, chat = str(uuid4()), uuid4()
    index = RagService(connect)
    artifacts = ArtifactService(connect, objects, index)
    objects.fail_upload = True
    with pytest.raises(ArtifactUnavailable):
        artifacts.create(owner, "failed.txt", "text/plain", b"Lost connection")
    assert artifacts.list(owner) == []

    objects.fail_upload = False
    old = ArtifactService(connect, objects).create(
        owner, "old.md", "text/markdown", b"Existing notes", chat_id=chat
    )
    unsupported = artifacts.create(
        owner, "old.csv", "text/csv", b"Example,1", chat_id=chat
    )
    index.prepare_chat(owner, chat)
    index.prepare_chat(owner, chat)
    assert {file.id: file.index_status for file in artifacts.list(owner)} == {
        old.id: "indexing",
        unsupported.id: None,
    }
    with connect() as conn:
        jobs = conn.execute(
            "SELECT file_id FROM public.z_profiler_rag_jobs WHERE owner_id = %s",
            (owner,),
        ).fetchall()
    assert jobs == [(old.id,)]


def test_same_account_upload_reuses_storage_and_search_index(store):
    connect, objects = store
    owner, other_owner = str(uuid4()), str(uuid4())
    first_chat, new_chat = uuid4(), uuid4()
    index = RagService(connect)
    artifacts = ArtifactService(connect, objects, index)
    body = b"Same document bytes. Reference 73146."
    first = artifacts.create(
        owner, "original.txt", "text/plain", body, chat_id=first_chat
    )
    pending = artifacts.create(
        owner, "renamed.md", "text/markdown", body, chat_id=new_chat
    )
    assert pending == first
    assert len(objects.objects) == 1

    job, _ = index._claim()
    with ThreadPoolExecutor(max_workers=1) as pool:
        index._process(pool, artifacts.read, job)
    ready = artifacts.create(
        owner, "renamed-again.txt", "text/plain", body, chat_id=new_chat
    )
    assert ready.id == first.id and ready.index_status == "ready"
    assert ready.filename == "original.txt"
    index.prepare_chat(owner, new_chat)
    assert index._claim() == (None, None)
    for chat_id in (first_chat, new_chat):
        assert artifacts.list(owner, chat_id=chat_id) == [ready]
        results = index.search(owner, chat_id, "73146")
        assert [UUID(item["file_id"]) for item in results["passages"]] == [first.id]
    assert len(objects.objects) == 1

    independent = artifacts.create(other_owner, "original.txt", "text/plain", body)
    changed = artifacts.create(owner, "original.txt", "text/plain", body + b" Revised.")
    assert len({first.id, independent.id, changed.id}) == 3
    assert len(objects.objects) == 3


def test_duplicate_prefers_existing_index_and_preserves_legacy_copies(store):
    connect, objects = store
    owner, legacy_chat, new_chat = str(uuid4()), uuid4(), uuid4()
    index = RagService(connect)
    artifacts = ArtifactService(connect, objects, index)
    body = b"Existing report text."
    ready = artifacts.create(owner, "indexed.txt", "text/plain", body, chat_id=uuid4())
    job, _ = index._claim()
    with ThreadPoolExecutor(max_workers=1) as pool:
        index._process(pool, artifacts.read, job)

    legacy_id = uuid4()
    legacy_key = f"legacy/{legacy_id}"
    objects.put_bytes(legacy_key, body, content_type="text/plain")
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO public.z_profiler_files (
                owner_id, id, filename, content_type, size_bytes, origin,
                object_key, checksum_sha256, created_at
            )
            SELECT owner_id, %s, 'legacy.txt', content_type, size_bytes, origin,
                %s, checksum_sha256, created_at - interval '1 day'
            FROM public.z_profiler_files WHERE owner_id = %s AND id = %s
            """,
            (legacy_id, legacy_key, owner, ready.id),
        )
    artifacts.attach(owner, legacy_chat, [legacy_id])

    reused = artifacts.create(owner, "again.txt", "text/plain", body, chat_id=new_chat)
    assert reused.id == ready.id and reused.index_status == "ready"
    assert [file.id for file in artifacts.list(owner, chat_id=legacy_chat)] == [
        legacy_id
    ]
    assert artifacts.list(owner, chat_id=new_chat) == [reused]
    assert len(artifacts.list(owner)) == len(objects.objects) == 2
    assert index._claim() == (None, None)


def test_delete_removes_blob_chat_links_and_indexed_passages(store):
    connect, objects = store
    owner, chat, second_chat = str(uuid4()), uuid4(), uuid4()
    index = RagService(connect)
    artifacts = ArtifactService(connect, objects, index)
    file = artifacts.create(
        owner, "report.txt", "text/plain", b"Sample reference 73146", chat_id=chat
    )
    artifacts.attach(owner, second_chat, [file.id])
    job, _ = index._claim()
    with ThreadPoolExecutor(max_workers=1) as pool:
        index._process(pool, artifacts.read, job)
    assert index.search(owner, chat, "73146")["passages"]

    kept = artifacts.create(
        owner, "notes.bin", "application/octet-stream", b"other", chat_id=chat
    )
    with pytest.raises(ArtifactNotFound):
        artifacts.delete(str(uuid4()), file.id)
    assert artifacts.get(owner, file.id).index_status == "ready"
    assert len(objects.objects) == 2
    assert artifacts.delete(owner, file.id) is True
    assert list(objects.objects.values()) == [b"other"]
    with pytest.raises(ArtifactNotFound):
        artifacts.get(owner, file.id)
    for linked_chat in (chat, second_chat):
        index.prepare_chat(owner, linked_chat)
        assert artifacts.list(owner, chat_id=linked_chat) == (
            [kept] if linked_chat == chat else []
        )
        assert index.search(owner, linked_chat, "73146") == {
            "indexing": False,
            "passages": [],
        }
    with connect() as conn:
        for table in (
            "z_profiler_chat_artifacts",
            "z_profiler_rag_passages",
            "z_profiler_rag_jobs",
            "z_profiler_file_deletions",
        ):
            assert (
                conn.execute(
                    f"SELECT 1 FROM public.{table} WHERE owner_id = %s AND file_id = %s",
                    (owner, file.id),
                ).fetchone()
                is None
            )


def test_delete_racing_with_indexing_retries_blob_cleanup_after_restart(store):
    connect, objects = store
    owner, chat = str(uuid4()), uuid4()
    index = RagService(connect)
    artifacts = ArtifactService(connect, objects, index)
    file = artifacts.create(
        owner, "report.txt", "text/plain", b"Sample reference 73146", chat_id=chat
    )
    captured = artifacts.read(owner, file.id)
    job, _ = index._claim()
    objects.fail_delete = True

    assert artifacts.delete(owner, file.id) is False
    assert objects.objects
    with pytest.raises(ArtifactNotFound):
        artifacts.read(owner, file.id)

    # The worker already read the bytes. Its stale claim must never restore the index.
    with ThreadPoolExecutor(max_workers=1) as pool:
        index._process(pool, lambda *_: captured, job)
    assert index.search(owner, chat, "73146") == {"indexing": False, "passages": []}
    with connect() as conn:
        assert (
            conn.execute(
                "SELECT 1 FROM public.z_profiler_rag_passages WHERE owner_id = %s AND file_id = %s",
                (owner, file.id),
            ).fetchone()
            is None
        )
    restarted = ArtifactService(connect, objects, index)
    assert restarted.retry_deletions() is True
    objects.fail_delete = False
    assert restarted.retry_deletions() is False
    assert not objects.objects
    with connect() as conn:
        assert (
            conn.execute(
                "SELECT 1 FROM public.z_profiler_file_deletions WHERE owner_id = %s AND file_id = %s",
                (owner, file.id),
            ).fetchone()
            is None
        )
