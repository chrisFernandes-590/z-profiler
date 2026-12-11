from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row

from . import embeddings, extraction

logger = logging.getLogger(__name__)

INDEX_VERSION = 1
MAX_ATTEMPTS = 3
LEASE_SECONDS = 90
HEARTBEAT_SECONDS = 25

_SCOPED_JOBS = """
    FROM public.z_profiler_chat_artifacts AS a
    JOIN public.z_profiler_rag_jobs AS j USING (owner_id, file_id)
    WHERE a.owner_id = %s AND a.chat_id = %s AND j.index_version = %s
        AND a.file_id = ANY(COALESCE(%s::uuid[], ARRAY[a.file_id]))
"""

_SEARCH = """
    WITH scoped AS MATERIALIZED (
        SELECT p.file_id, p.position, p.location, p.passage, p.embedding, p.terms, f.filename
        FROM public.z_profiler_chat_artifacts AS a
        JOIN public.z_profiler_rag_jobs AS j USING (owner_id, file_id)
        JOIN public.z_profiler_rag_passages AS p USING (owner_id, file_id, index_version)
        JOIN public.z_profiler_files AS f ON f.owner_id = a.owner_id AND f.id = a.file_id
        WHERE a.owner_id = %s AND a.chat_id = %s AND j.index_version = %s
            AND a.file_id = ANY(COALESCE(%s::uuid[], ARRAY[a.file_id]))
            AND j.state IN ('ready', 'partial')
    ),
    semantic AS (
        SELECT file_id, position,
            row_number() OVER (ORDER BY embedding <=> %s::vector, file_id, position) AS rank
        FROM scoped
        ORDER BY rank
        LIMIT 20
    ),
    keywords AS (
        SELECT file_id, position,
            row_number() OVER (ORDER BY ts_rank_cd(terms, query) DESC, file_id, position) AS rank
        FROM scoped
        CROSS JOIN (
            SELECT COALESCE(string_agg(quote_literal(term), ' | '), '')::tsquery AS query
            FROM unnest(tsvector_to_array(to_tsvector('simple', %s))) AS terms(term)
        ) AS lookup
        WHERE terms @@ query
        ORDER BY rank
        LIMIT 20
    ),
    ranked AS (
        SELECT file_id, position, sum(score) AS score
        FROM (
            SELECT file_id, position, 1.0 / (60 + rank) AS score FROM semantic
            UNION ALL
            SELECT file_id, position, 1.0 / (60 + rank) AS score FROM keywords
        ) AS matches
        GROUP BY file_id, position
    )
    SELECT file_id::text, filename, location, passage AS excerpt
    FROM ranked JOIN scoped USING (file_id, position)
    ORDER BY score DESC, file_id, position
    LIMIT 5
"""


def apply_rag_schema(connection: psycopg.Connection) -> None:
    connection.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))


class RagService:
    def __init__(self, connect: Callable[[], psycopg.Connection]):
        self._connect = connect
        self._wake = Event()
        self._stop = Event()
        self._worker = None

    def enqueue_upload(self, connection, owner_id, file_id, filename, checksum) -> bool:
        if not extraction.supports_indexing(filename):
            return False
        connection.execute(
            """
            INSERT INTO public.z_profiler_rag_jobs (owner_id, file_id, index_version, checksum_sha256)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            """,
            (owner_id, file_id, INDEX_VERSION, checksum),
        )
        return True

    def statuses(self, connection, owner_id: str, ids: list[UUID]) -> dict[UUID, str]:
        if not ids:
            return {}
        statuses = dict(connection.execute(
            """
            SELECT file_id, CASE WHEN state IN ('queued', 'processing') THEN 'indexing' ELSE state END
            FROM public.z_profiler_rag_jobs
            WHERE owner_id = %s AND file_id = ANY(%s) AND index_version = %s
            """,
            (owner_id, ids, INDEX_VERSION),
        ).fetchall())
        if "indexing" in statuses.values():
            self.wake()
        return statuses

    def prepare_chat(self, owner_id: str, chat_id: UUID) -> None:
        try:
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT f.id, f.filename
                    FROM public.z_profiler_chat_artifacts AS a
                    JOIN public.z_profiler_files AS f
                        ON f.owner_id = a.owner_id AND f.id = a.file_id
                    WHERE a.owner_id = %s AND a.chat_id = %s AND f.origin = 'upload'
                        AND NOT EXISTS (
                            SELECT 1 FROM public.z_profiler_rag_jobs AS j
                            WHERE j.owner_id = a.owner_id AND j.file_id = a.file_id
                                AND j.index_version = %s
                        )
                    """,
                    (owner_id, chat_id, INDEX_VERSION),
                ).fetchall()
                ids = [file_id for file_id, filename in rows if extraction.supports_indexing(filename)]
                if ids:
                    conn.execute(
                        """
                        INSERT INTO public.z_profiler_rag_jobs (
                            owner_id, file_id, index_version, checksum_sha256
                        )
                        SELECT owner_id, id, %s, checksum_sha256
                        FROM public.z_profiler_files
                        WHERE owner_id = %s AND id = ANY(%s)
                        ON CONFLICT DO NOTHING
                        """,
                        (INDEX_VERSION, owner_id, ids),
                    )
        except psycopg.Error as exc:
            logger.warning("Could not prepare document indexing (%s)", type(exc).__name__)
            return
        if ids:
            self.wake()

    def search(
        self, owner_id: str, chat_id: UUID, query: str, *,
        file_id: UUID | None = None, file_ids: list[UUID] | None = None,
    ) -> dict:
        args = (owner_id, chat_id, INDEX_VERSION, [file_id] if file_id is not None else file_ids)
        with self._connect() as conn:
            pending_ids, searchable = conn.execute(
                """
                SELECT array_agg(a.file_id ORDER BY a.created_at DESC)
                        FILTER (WHERE j.state IN ('queued', 'processing')),
                    COALESCE(bool_or(j.state IN ('ready', 'partial')), false)
                """ + _SCOPED_JOBS,
                args,
            ).fetchone()
        indexing = bool(pending_ids)
        if indexing:
            self.wake()
        result = {"passages": [], "indexing": indexing}
        if pending_ids:
            result["pending_ids"] = pending_ids[:3]
        if not searchable:
            return result
        vector, = embeddings.embed([query])
        with self._connect() as conn:
            with conn.cursor(row_factory=dict_row) as cursor:
                passages = cursor.execute(
                    _SEARCH, (*args, json.dumps(vector, allow_nan=False), query)
                ).fetchall()
        return {**result, "passages": passages}

    def start(self, read_file) -> None:
        self._stop.clear()
        self._worker = Thread(
            target=self._run, args=(read_file,), name="rag-index-queue", daemon=True
        )
        self._worker.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self.wake()
        if self._worker is not None:
            self._worker.join(timeout=1)

    def _run(self, read_file) -> None:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="rag-index") as pool:
            while not self._stop.is_set():
                self._wake.clear()
                try:
                    job, next_run = self._claim()
                    if job is not None:
                        self._process(pool, read_file, job)
                        continue
                    delay = (
                        max(0.1, (next_run - datetime.now(timezone.utc)).total_seconds())
                        if next_run else None
                    )
                except psycopg.Error as exc:
                    logger.warning("Indexing queue temporarily unavailable (%s)", type(exc).__name__)
                    delay = 30
                if not self._stop.is_set():
                    self._wake.wait(delay)

    def _claim(self):
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE public.z_profiler_rag_jobs SET state = 'unavailable', claim_token = NULL
                WHERE index_version = %s AND state = 'processing'
                    AND available_at <= CURRENT_TIMESTAMP AND attempts >= %s
                """,
                (INDEX_VERSION, MAX_ATTEMPTS),
            )
            with conn.cursor(row_factory=dict_row) as cursor:
                job = cursor.execute(
                    """
                    WITH next_job AS (
                        SELECT owner_id, file_id, index_version
                        FROM public.z_profiler_rag_jobs
                        WHERE index_version = %s AND state IN ('queued', 'processing')
                            AND available_at <= CURRENT_TIMESTAMP AND attempts < %s
                        ORDER BY available_at, file_id
                        LIMIT 1 FOR UPDATE SKIP LOCKED
                    )
                    UPDATE public.z_profiler_rag_jobs AS j
                    SET state = 'processing', attempts = attempts + 1, claim_token = %s,
                        available_at = CURRENT_TIMESTAMP + %s * interval '1 second'
                    FROM next_job AS n
                    WHERE (j.owner_id, j.file_id, j.index_version)
                        = (n.owner_id, n.file_id, n.index_version)
                    RETURNING j.owner_id, j.file_id, j.claim_token, j.attempts
                    """,
                    (INDEX_VERSION, MAX_ATTEMPTS, uuid4(), LEASE_SECONDS),
                ).fetchone()
            if job:
                return job, None
            next_run, = conn.execute(
                """
                SELECT min(available_at) FROM public.z_profiler_rag_jobs
                WHERE index_version = %s AND state IN ('queued', 'processing')
                """,
                (INDEX_VERSION,),
            ).fetchone()
        return None, next_run

    @staticmethod
    def _build_passages(read_file, job):
        artifact, data = read_file(job["owner_id"], job["file_id"])
        document = extraction.extract_document(artifact.filename, data)
        del data
        if not document.passages:
            return "unavailable", []
        state = "partial" if document.partial else "ready"
        rows = []
        for start in range(0, len(document.passages), 16):
            batch = document.passages[start:start + 16]
            vectors = embeddings.embed([passage.text for passage in batch])
            rows.extend(
                (position, passage.location, passage.text, json.dumps(vector, allow_nan=False))
                for position, (passage, vector) in enumerate(zip(batch, vectors, strict=True), start)
            )
        return state, rows

    def _process(self, pool, read_file, job) -> None:
        key = (job["owner_id"], job["file_id"], INDEX_VERSION, job["claim_token"])
        future = pool.submit(self._build_passages, read_file, job)
        try:
            while not self._stop.is_set():
                try:
                    state, rows = future.result(timeout=HEARTBEAT_SECONDS)
                    break
                except TimeoutError:
                    if future.done():
                        raise
                    try:
                        with self._connect() as conn:
                            conn.execute(
                                """
                                UPDATE public.z_profiler_rag_jobs
                                SET available_at = CURRENT_TIMESTAMP + %s * interval '1 second'
                                WHERE (owner_id, file_id, index_version, claim_token)
                                    = (%s, %s, %s, %s)
                                """,
                                (LEASE_SECONDS, *key),
                            )
                    except psycopg.Error as exc:
                        logger.warning("Could not renew indexing lease (%s)", type(exc).__name__)
            else:
                return
        except extraction.DocumentUnavailable:
            state, rows = "unavailable", []
        except psycopg.Error:
            raise
        except Exception as exc:
            logger.warning("Could not index document (%s)", type(exc).__name__)
            state = "queued" if job["attempts"] < MAX_ATTEMPTS else "unavailable"
            rows = []

        with self._connect() as conn:
            result = conn.execute(
                """
                UPDATE public.z_profiler_rag_jobs
                SET state = %s, claim_token = NULL,
                    available_at = CURRENT_TIMESTAMP + %s * interval '1 second'
                WHERE (owner_id, file_id, index_version, claim_token) = (%s, %s, %s, %s)
                """,
                (state, 15 * job["attempts"], *key),
            )
            if result.rowcount and rows:
                with conn.cursor() as cursor:
                    cursor.executemany(
                        """
                        INSERT INTO public.z_profiler_rag_passages (
                            owner_id, file_id, index_version, position, location, passage, embedding
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s::vector)
                        """,
                        ((*key[:3], *row) for row in rows),
                    )
