from dataclasses import dataclass

from fastapi import HTTPException, Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser


@dataclass(frozen=True)
class ReceivedFile:
    filename: str
    content_type: str
    data: bytes


async def read_uploaded_file(request: Request, *, max_bytes: int, limit_label: str) -> ReceivedFile:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "multipart/form-data":
        raise HTTPException(415, "Upload the file as multipart/form-data.")

    async def bounded_form_stream():
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            # The request also contains the multipart boundary and headers.
            if received > max_bytes + 8 * 1024:
                raise HTTPException(413, f"Choose a file up to {limit_label}.")
            yield chunk

    try:
        form = await MultiPartParser(
            request.headers, bounded_form_stream(), max_files=1, max_fields=0
        ).parse()
    except MultiPartException as exc:
        raise HTTPException(422, "Upload one file in the file field.") from exc

    try:
        file = form.get("file")
        if not isinstance(file, UploadFile) or not file.filename:
            raise HTTPException(422, "Upload one file in the file field.")
        data = await file.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise HTTPException(413, f"Choose a file up to {limit_label}.")
        return ReceivedFile(file.filename, file.content_type or "application/octet-stream", data)
    finally:
        await form.close()
