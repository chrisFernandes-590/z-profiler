"""Bounded, data-only previews of text-based chat attachments."""

import codecs
import csv
import json
from io import StringIO
from itertools import islice

MAX_PREVIEW_BYTES = 512 * 1024
PAGE_ROWS = 6
MAX_COLUMNS = 12
MAX_FIELD_CHARS = 60
MAX_TEXT_LINE_CHARS = 640
TEXT_CONTROLS = frozenset("\t\r\n\f")


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _json_number_error(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def parse_json(text: str):
    return json.loads(text, parse_constant=_json_number_error)


def is_safe_text(text: str) -> bool:
    return all(
        char in TEXT_CONTROLS or (ord(char) >= 32 and ord(char) != 127) for char in text
    )


def _text_page(text: str, offset: int) -> dict:
    lines = text.splitlines()
    page = lines[offset : offset + PAGE_ROWS]
    return {
        "offset": offset,
        "next_offset": offset + len(page) if offset + len(page) < len(lines) else None,
        "lines": [_clip(line, MAX_TEXT_LINE_CHARS) for line in page],
        "cells_clipped": any(len(line) > MAX_TEXT_LINE_CHARS for line in page),
    }


def _delimited_page(text: str, offset: int, delimiter: str, prefix_limited: bool) -> dict:
    if prefix_limited:
        # A partial last line may end in the middle of an unquoted field.
        text = text.rpartition("\n")[0]
    records = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
    header = []
    rows: list[list[str]] = []
    try:
        header = next((row for row in records if any(row)), [])
        nonempty = (row for row in records if any(row))
        for row in islice(nonempty, offset, offset + PAGE_ROWS + 1):
            rows.append(row)
    except csv.Error:
        if not prefix_limited:
            return {"note": "Delimited table parsing failed.", **_text_page(text, offset)}
    page = rows[:PAGE_ROWS]
    truncated_columns = len(header) > MAX_COLUMNS or any(len(row) > MAX_COLUMNS for row in page)
    truncated_fields = any(
        len(cell) > MAX_FIELD_CHARS for row in (header, *page) for cell in row[:MAX_COLUMNS]
    )
    return {
        "columns": [_clip(value, MAX_FIELD_CHARS) for value in header[:MAX_COLUMNS]],
        "column_count": len(header),
        "offset": offset,
        "next_offset": offset + PAGE_ROWS if len(rows) > PAGE_ROWS else None,
        "rows": [[_clip(value, MAX_FIELD_CHARS) for value in row[:MAX_COLUMNS]] for row in page],
        "cells_clipped": truncated_columns or truncated_fields,
    }


def _json_page(text: str, offset: int, prefix_limited: bool) -> dict:
    if prefix_limited:
        return {
            "note": "The file exceeds the structured JSON preview limit.",
            **_text_page(text, offset),
        }
    try:
        value = parse_json(text)
    except (ValueError, RecursionError):
        return {"note": "The file could not be parsed as JSON.", **_text_page(text, offset)}
    if isinstance(value, list):
        page = value[offset : offset + PAGE_ROWS]
        root_type, item_count = "array", len(value)
    elif isinstance(value, dict):
        page = [{key: item} for key, item in islice(value.items(), offset, offset + PAGE_ROWS)]
        root_type, item_count = "object", len(value)
    else:
        page = [value] if offset == 0 else []
        root_type, item_count = "scalar", 1
    try:
        serialized = [json.dumps(item, ensure_ascii=True) for item in page]
    except RecursionError:
        return {"note": "The JSON is too deeply nested for a preview.", **_text_page(text, offset)}
    next_offset = offset + len(page) if offset + len(page) < item_count else None
    return {
        "root_type": root_type,
        "item_count": item_count,
        "offset": offset,
        "next_offset": next_offset,
        "items": [_clip(item, MAX_TEXT_LINE_CHARS) for item in serialized],
        "cells_clipped": any(len(item) > MAX_TEXT_LINE_CHARS for item in serialized),
    }


def is_image_attachment(filename: str, content_type: str) -> bool:
    suffix = filename.rpartition(".")[2].lower()
    return content_type.lower().startswith("image/") or suffix in {
        "png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff", "svg", "heic", "heif", "avif",
    }


def preview_file(
    filename: str, content_type: str, data: bytes, *, offset: int, sheet: str | None = None
) -> dict:
    suffix = filename.rpartition(".")[2].lower()
    media_type = content_type.split(";", 1)[0].strip().lower()
    xlsx_media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if suffix == "xlsx" or media_type == xlsx_media_type:
        from .xlsx_preview import preview_xlsx

        return {"format": "xlsx", "untrusted": True, **preview_xlsx(data, offset, sheet)}
    if data.startswith(b"%PDF-") or media_type == "application/pdf":
        return {"format": "pdf", "note": "Download this PDF to read its contents."}
    if is_image_attachment(filename, media_type):
        return {"format": "image", "note": "This text preview does not include image pixels."}
    prefix_limited = len(data) > MAX_PREVIEW_BYTES
    encoding = (
        "utf-16"
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
        else "utf-8-sig"
    )
    try:
        decoder = codecs.getincrementaldecoder(encoding)("strict")
        text = decoder.decode(data[:MAX_PREVIEW_BYTES], final=not prefix_limited)
    except UnicodeError:
        text = None
    if text is None or not is_safe_text(text):
        return {
            "format": "opaque",
            "note": "A text preview is unavailable for this file. The original can be downloaded.",
        }

    if suffix == "csv" or media_type == "text/csv":
        format_name = "csv"
        preview = _delimited_page(text, offset, ",", prefix_limited)
    elif suffix == "tsv" or media_type == "text/tab-separated-values":
        format_name = "tsv"
        preview = _delimited_page(text, offset, "\t", prefix_limited)
    elif suffix == "json" or media_type == "application/json":
        format_name = "json"
        preview = _json_page(text, offset, prefix_limited)
    else:
        format_name = "text"
        preview = _text_page(text, offset)
    return {"format": format_name, "untrusted": True, "prefix_limited": prefix_limited, **preview}
