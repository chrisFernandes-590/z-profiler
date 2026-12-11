from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import UUID, uuid4

import psycopg
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel

from .s3_compatible import S3ObjectStorage

if TYPE_CHECKING:
    from app.rag.service import RagService

MAX_ARTIFACT_BYTES = 10 * 1024 * 1024
ArtifactOrigin = Literal["upload", "agent"]
logger = logging.getLogger(__name__)

_CONTENT_TYPE = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+/[A-Za-z0-9!#$%&'*+.^_`|~-]+")
_METADATA = "f.id, f.filename, f.content_type, f.size_bytes, f.origin, f.created_at"
_SERVICE_ERRORS = (psycopg.Error, BotoCoreError, ClientError)
_DELETION_BATCH_SIZE = 5
_DUPLICATE_PREFERENCE = {"ready": 0, "partial": 1, "indexing": 2, "unavailable": 3, None: 4}


class ArtifactNotFound(LookupError):
    pass


class ArtifactUnavailable(RuntimeError):
    pass


class ArtifactOut(BaseModel):
    id: UUID
    filename: str
    content_type: str
    size_bytes: int
    origin: ArtifactOrigin
    created_at: datetime
    index_status: Literal["indexing", "ready", "partial", "unavailable"] | None = None


def _metadata(row: tuple) -> ArtifactOut:
    return ArtifactOut(
        id=row[0],
        filename=row[1],
        content_type=row[2],
        size_bytes=row[3],
        origin=row[4],
        created_at=row[5],
    )


def apply_artifact_schema(connection: psycopg.Connection) -> None:
    connection.execute(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


class ArtifactService:
    def __init__(
        self,
        connect: Callable[[], psycopg.Connection],
        storage: S3ObjectStorage,
        rag: RagService | None = None,
    ):
        self._connect = connect
        self._storage = storage
        self._rag = rag

    def create(
        self,
        owner_id: str,
        filename: str,
        content_type: str,
        data: bytes,
        *,
        origin: ArtifactOrigin = "upload",
        chat_id: UUID | None = None,
    ) -> ArtifactOut:
        filename = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
        if (
            not filename
            or filename in {".", ".."}
            or len(filename) > 255
            or any(ord(char) < 32 or 127 <= ord(char) < 160 for char in filename)
        ):
            raise ValueError("Provide a file name of up to 255 characters without control characters.")
        if len(data) > MAX_ARTIFACT_BYTES:
            raise ValueError("Choose a file up to 10 MiB.")

        content_type = content_type.partition(";")[0].strip().lower()
        if len(content_type) > 255 or not _CONTENT_TYPE.fullmatch(content_type):
            content_type = "application/octet-stream"
        checksum = sha256(data).hexdigest()
        try:
            with self._connect() as connection:
                if origin == "upload":
                    existing = self._find_duplicate_upload(connection, owner_id, checksum)
                    if existing is not None:
                        if chat_id is not None:
                            self._link(connection, owner_id, chat_id, [existing.id])
                        return existing
                file_id = uuid4()
                namespace = sha256(owner_id.encode()).hexdigest()
                key = f"files/{namespace}/{file_id}"
                row = connection.execute(
                    """
                    INSERT INTO public.z_profiler_files (
                        owner_id, id, filename, content_type, size_bytes, origin,
                        object_key, checksum_sha256
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, filename, content_type, size_bytes, origin, created_at
                    """,
                    (owner_id, file_id, filename, content_type, len(data), origin, key, checksum),
                ).fetchone()
                assert row is not None
                artifact = _metadata(row)
                if chat_id is not None:
                    self._link(connection, owner_id, chat_id, [file_id])
                if (
                    self._rag and chat_id is not None and origin == "upload"
                    and self._rag.enqueue_upload(connection, owner_id, file_id, filename, checksum)
                ):
                    artifact.index_status = "indexing"
                # The metadata and its chat link become visible only after the object write.
                self._storage.put_bytes(key, data, content_type=content_type)
        except _SERVICE_ERRORS as exc:
            logger.warning("Could not save artifact (%s)", type(exc).__name__)
            raise ArtifactUnavailable("File could not be saved. Try again.") from exc
        if self._rag and artifact.index_status == "indexing":
            self._rag.wake()
        return artifact

    def _find_duplicate_upload(
        self, connection: psycopg.Connection, owner_id: str, checksum: str,
    ) -> ArtifactOut | None:
        # Hold the lock through storage and commit so a simultaneous upload sees the saved row.
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"z_profiler_upload:{owner_id}:{checksum}",),
        )
        rows = connection.execute(
            f"""
            SELECT {_METADATA}
            FROM public.z_profiler_files AS f
            WHERE f.owner_id = %s AND f.checksum_sha256 = %s AND f.origin = 'upload'
            ORDER BY f.created_at, f.id
            FOR KEY SHARE
            """,
            (owner_id, checksum),
        ).fetchall()
        matches = [_metadata(row) for row in rows]
        self._include_index_status(connection, owner_id, matches)
        # Existing duplicates keep their links. Prefer one with a usable index.
        return min(
            matches, key=lambda artifact: _DUPLICATE_PREFERENCE[artifact.index_status], default=None
        )

    def list(
        self,
        owner_id: str,
        *,
        chat_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ArtifactOut]:
        try:
            with self._connect() as connection:
                if chat_id is None:
                    rows = connection.execute(
                        f"""
                        SELECT {_METADATA}
                        FROM public.z_profiler_files AS f
                        WHERE f.owner_id = %s
                        ORDER BY f.created_at DESC, f.id DESC
                        LIMIT %s OFFSET %s
                        """,
                        (owner_id, limit, offset),
                    ).fetchall()
                else:
                    rows = connection.execute(
                        f"""
                        SELECT {_METADATA}
                        FROM public.z_profiler_chat_artifacts AS a
                        JOIN public.z_profiler_files AS f
                            ON f.owner_id = a.owner_id AND f.id = a.file_id
                        WHERE a.owner_id = %s AND a.chat_id = %s
                        ORDER BY a.created_at DESC, a.file_id DESC
                        LIMIT %s OFFSET %s
                        """,
                        (owner_id, chat_id, limit, offset),
                    ).fetchall()
                artifacts = [_metadata(row) for row in rows]
                self._include_index_status(connection, owner_id, artifacts)
        except psycopg.Error as exc:
            logger.warning("Could not list artifacts (%s)", type(exc).__name__)
            raise ArtifactUnavailable("Files are temporarily unavailable.") from exc
        return artifacts

    def get(self, owner_id: str, file_id: UUID) -> ArtifactOut:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    f"""
                    SELECT {_METADATA}
                    FROM public.z_profiler_files AS f
                    WHERE f.owner_id = %s AND f.id = %s
                    """,
                    (owner_id, file_id),
                ).fetchone()
                if row is None:
                    raise ArtifactNotFound("File not found.")
                artifact = _metadata(row)
                self._include_index_status(connection, owner_id, [artifact])
        except psycopg.Error as exc:
            logger.warning("Could not load artifact metadata (%s)", type(exc).__name__)
            raise ArtifactUnavailable("File is temporarily unavailable.") from exc
        return artifact

    def _include_index_status(self, connection, owner_id: str, artifacts: list[ArtifactOut]) -> None:
        if self._rag:
            statuses = self._rag.statuses(connection, owner_id, [artifact.id for artifact in artifacts])
            for artifact in artifacts:
                artifact.index_status = statuses.get(artifact.id)

    def delete(self, owner_id: str, file_id: UUID) -> bool:
        """Remove a file from the app and report whether object cleanup completed."""
        try:
            with self._connect() as connection:
                deleted = connection.execute(
                    """
                    WITH removed AS (
                        DELETE FROM public.z_profiler_files
                        WHERE owner_id = %s AND id = %s
                        RETURNING owner_id, id, object_key
                    )
                    INSERT INTO public.z_profiler_file_deletions (owner_id, file_id, object_key)
                    SELECT owner_id, id, object_key FROM removed
                    """,
                    (owner_id, file_id),
                ).rowcount
                if not deleted:
                    pending = connection.execute(
                        """
                        SELECT 1 FROM public.z_profiler_file_deletions
                        WHERE owner_id = %s AND file_id = %s
                        """,
                        (owner_id, file_id),
                    ).fetchone()
                    if pending is None:
                        raise ArtifactNotFound("File not found.")
        except psycopg.Error as exc:
            logger.warning("Could not delete artifact (%s)", type(exc).__name__)
            raise ArtifactUnavailable("File could not be deleted. Try again.") from exc
        return self._remove_pending_object(owner_id, file_id)

    def retry_deletions(self) -> bool:
        """Retry a bounded batch and report whether another pass may be needed."""
        try:
            with self._connect() as connection:
                pending = connection.execute(
                    """
                    SELECT owner_id, file_id FROM public.z_profiler_file_deletions
                    ORDER BY created_at, owner_id, file_id
                    LIMIT %s
                    """,
                    (_DELETION_BATCH_SIZE,),
                ).fetchall()
        except psycopg.Error as exc:
            logger.warning("Could not load pending file deletions (%s)", type(exc).__name__)
            return True
        more_work = len(pending) == _DELETION_BATCH_SIZE
        for owner_id, file_id in pending:
            if not self._remove_pending_object(owner_id, file_id):
                more_work = True
        return more_work

    def _remove_pending_object(self, owner_id: str, file_id: UUID) -> bool:
        try:
            with self._connect() as connection:
                pending = connection.execute(
                    """
                    SELECT object_key FROM public.z_profiler_file_deletions
                    WHERE owner_id = %s AND file_id = %s
                    FOR UPDATE
                    """,
                    (owner_id, file_id),
                ).fetchone()
                if pending is not None:
                    self._storage.delete_bytes(pending[0])
                    connection.execute(
                        """
                        DELETE FROM public.z_profiler_file_deletions
                        WHERE owner_id = %s AND file_id = %s
                        """,
                        (owner_id, file_id),
                    )
        except _SERVICE_ERRORS as exc:
            logger.warning("File storage cleanup needs a retry (%s)", type(exc).__name__)
            return False
        return True

    def read(
        self, owner_id: str, file_id: UUID, *, chat_id: UUID | None = None
    ) -> tuple[ArtifactOut, bytes]:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    f"""
                    SELECT {_METADATA}, f.object_key, f.checksum_sha256
                    FROM public.z_profiler_files AS f
                    WHERE f.owner_id = %s AND f.id = %s
                        AND (%s::uuid IS NULL OR EXISTS (
                            SELECT 1 FROM public.z_profiler_chat_artifacts AS a
                            WHERE a.owner_id = f.owner_id AND a.file_id = f.id
                                AND a.chat_id = %s
                        ))
                    """,
                    (owner_id, file_id, chat_id, chat_id),
                ).fetchone()
            if row is None:
                raise ArtifactNotFound("File not found.")
            artifact = _metadata(row)
            data = self._storage.get_bytes(row[6], max_bytes=artifact.size_bytes)
            if len(data) != artifact.size_bytes or sha256(data).hexdigest() != row[7]:
                raise ValueError("Stored object differs from its metadata")
        except (*_SERVICE_ERRORS, ValueError) as exc:
            logger.warning("Could not read artifact (%s)", type(exc).__name__)
            raise ArtifactUnavailable("File is temporarily unavailable.") from exc
        return artifact, data

    def attach(self, owner_id: str, chat_id: UUID, file_ids: list[UUID]) -> list[ArtifactOut]:
        file_ids = list(dict.fromkeys(file_ids))
        if not file_ids:
            return []
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    f"""
                    SELECT {_METADATA}
                    FROM public.z_profiler_files AS f
                    WHERE f.owner_id = %s AND f.id = ANY(%s)
                    FOR KEY SHARE
                    """,
                    (owner_id, file_ids),
                ).fetchall()
                if len(rows) != len(file_ids):
                    raise ArtifactNotFound("One or more files could not be found.")
                metadata = {row[0]: _metadata(row) for row in rows}
                self._link(connection, owner_id, chat_id, file_ids)
        except psycopg.Error as exc:
            logger.warning("Could not attach artifacts (%s)", type(exc).__name__)
            raise ArtifactUnavailable("Files could not be attached. Try again.") from exc
        return [metadata[file_id] for file_id in file_ids]

    @staticmethod
    def _link(
        connection: psycopg.Connection, owner_id: str, chat_id: UUID, file_ids: list[UUID]
    ) -> None:
        connection.execute(
            """
            INSERT INTO public.z_profiler_chat_artifacts (owner_id, chat_id, file_id)
            SELECT %s, %s, unnest(%s::uuid[])
            ON CONFLICT (owner_id, chat_id, file_id) DO NOTHING
            """,
            (owner_id, chat_id, file_ids),
        )
