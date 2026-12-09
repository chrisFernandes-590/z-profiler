from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel

from .s3_compatible import S3ObjectStorage

MAX_ARTIFACT_BYTES = 10 * 1024 * 1024
ArtifactOrigin = Literal["upload", "agent"]
logger = logging.getLogger(__name__)

_CONTENT_TYPE = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+/[A-Za-z0-9!#$%&'*+.^_`|~-]+")
_METADATA = "f.id, f.filename, f.content_type, f.size_bytes, f.origin, f.created_at"
_SERVICE_ERRORS = (psycopg.Error, BotoCoreError, ClientError)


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
    def __init__(self, connect: Callable[[], psycopg.Connection], storage: S3ObjectStorage):
        self._connect = connect
        self._storage = storage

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
        file_id = uuid4()
        namespace = sha256(owner_id.encode()).hexdigest()
        key = f"files/{namespace}/{file_id}"
        checksum = sha256(data).hexdigest()
        try:
            with self._connect() as connection:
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
                # The metadata and its chat link become visible only after the object write.
                self._storage.put_bytes(key, data, content_type=content_type)
        except _SERVICE_ERRORS as exc:
            logger.warning("Could not save artifact (%s)", type(exc).__name__)
            raise ArtifactUnavailable("File could not be saved. Try again.") from exc
        return artifact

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
        except psycopg.Error as exc:
            logger.warning("Could not list artifacts (%s)", type(exc).__name__)
            raise ArtifactUnavailable("Files are temporarily unavailable.") from exc
        return [_metadata(row) for row in rows]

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
        except psycopg.Error as exc:
            logger.warning("Could not load artifact metadata (%s)", type(exc).__name__)
            raise ArtifactUnavailable("File is temporarily unavailable.") from exc
        if row is None:
            raise ArtifactNotFound("File not found.")
        return _metadata(row)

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
