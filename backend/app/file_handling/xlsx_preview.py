"""Read a small workbook preview without extracting archives or evaluating formulas."""

import posixpath
from io import BytesIO
from itertools import islice
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as DecompressionError

from lxml import etree

MAX_WORKBOOK_BYTES = 2 * 1024 * 1024
MAX_MEMBER_BYTES = 512 * 1024
MAX_MEMBERS = 256
MAX_SHEET_NAMES = 16
MAX_COLUMNS = 12
PAGE_ROWS = 6
MAX_CELL_CHARS = 60


def _xml(archive: ZipFile, path: str):
    entry = archive.getinfo(path)
    if (
        entry.file_size > MAX_MEMBER_BYTES
        or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
        or entry.flag_bits & 1
    ):
        raise ValueError("Workbook member exceeds preview limits")
    with archive.open(entry) as member:
        data = member.read(MAX_MEMBER_BYTES + 1)
    if len(data) > MAX_MEMBER_BYTES:
        raise ValueError("Workbook member exceeds preview limits")
    parser = etree.XMLParser(
        resolve_entities=False, load_dtd=False, no_network=True, remove_comments=True
    )
    root = etree.fromstring(data, parser=parser)
    if root.getroottree().docinfo.doctype:
        raise ValueError("Workbook XML contains a document type")
    return root


def _column_index(reference: str, fallback: int) -> int:
    index = 0
    for letter in reference:
        if not "A" <= letter <= "Z":
            break
        index = index * 26 + ord(letter) - ord("A") + 1
        if index > MAX_COLUMNS:
            return index - 1
    return index - 1 if index else fallback


def _cell_value(cell, shared_strings: list[str]) -> str:
    kind = cell.get("t")
    if kind == "inlineStr":
        return "".join(part.text or "" for part in cell.iter("{*}t"))
    value = cell.findtext("{*}v", default="")
    if kind == "s" and value.isascii() and value.isdecimal() and len(value) <= 6:
        index = int(value)
        return shared_strings[index] if index < len(shared_strings) else ""
    return value


def preview_xlsx(data: bytes, offset: int, sheet: str | None) -> dict:
    if len(data) > MAX_WORKBOOK_BYTES:
        return {"note": "The workbook exceeds the XLSX preview limit."}
    metadata = {}
    try:
        with ZipFile(BytesIO(data)) as archive:
            if len(archive.infolist()) > MAX_MEMBERS:
                return {"note": "The workbook exceeds the XLSX preview member limit."}
            workbook = _xml(archive, "xl/workbook.xml")
            worksheets = workbook.findall(".//{*}sheets/{*}sheet")
            names = [item.get("name", "") for item in worksheets]
            metadata = {
                "sheets": [name[:80] for name in names[:MAX_SHEET_NAMES]],
                "sheet_count": len(names),
            }
            if not names or (sheet is not None and sheet not in names):
                return {**metadata, "note": "Choose a listed worksheet."}
            selected = worksheets[names.index(sheet)] if sheet is not None else worksheets[0]
            relationship_id = next(
                (value for key, value in selected.attrib.items() if key.endswith("}id")), None
            )
            if relationship_id is None:
                raise ValueError("Missing worksheet relationship")
            relationships = _xml(archive, "xl/_rels/workbook.xml.rels")
            target = next(
                (
                    rel.get("Target", "")
                    for rel in relationships
                    if rel.get("Id") == relationship_id and rel.get("TargetMode") != "External"
                ),
                "",
            )
            path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else f"xl/{target}")
            if not path.startswith("xl/worksheets/") or not path.endswith(".xml"):
                raise ValueError("Unsupported worksheet path")
            worksheet = _xml(archive, path)
            strings = []
            if "xl/sharedStrings.xml" in archive.NameToInfo:
                shared = _xml(archive, "xl/sharedStrings.xml")
                strings = ["".join(part.text or "" for part in item.iter("{*}t")) for item in shared]
            row_elements = worksheet.iterfind(".//{*}sheetData/{*}row")
            rows = list(islice(row_elements, offset, offset + PAGE_ROWS + 1))
            page = []
            clipped = False
            for row in rows[:PAGE_ROWS]:
                cells: list[str] = []
                for cell in row.iterchildren("{*}c"):
                    index = _column_index(cell.get("r", ""), len(cells))
                    if index >= MAX_COLUMNS:
                        clipped = True
                        continue
                    value = _cell_value(cell, strings)
                    clipped |= len(value) > MAX_CELL_CHARS
                    while len(cells) <= index:
                        cells.append("")
                    cells[index] = value[:MAX_CELL_CHARS]
                page.append({"row": row.get("r"), "cells": cells})
    except (
        BadZipFile,
        DecompressionError,
        etree.XMLSyntaxError,
        KeyError,
        OSError,
        RuntimeError,
        ValueError,
    ):
        return {**metadata, "note": "The worksheet is unreadable or exceeds the preview limits."}
    return {
        **metadata,
        "sheet": selected.get("name", "")[:80],
        "offset": offset,
        "next_offset": offset + PAGE_ROWS if len(rows) > PAGE_ROWS else None,
        "rows": page,
        "cells_clipped": clipped,
    }
