from __future__ import annotations

import math
import os
import subprocess
from bisect import bisect_left
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile

from .embeddings import passage_spans

SUPPORTED_EXTENSIONS = frozenset({".pdf", ".docx", ".txt", ".md", ".markdown"})
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_DOCUMENT_CHARS = 200_000
MAX_PASSAGES = 500
MAX_PDF_PAGES = 200
MIN_PDF_TEXT_CHARS = 30
MAX_OCR_IMAGES = 10
MAX_OCR_SIDE = 2300
MAX_IMAGE_PIXELS = 8_000_000
MAX_DOCX_EXPANSION = 32 * 1024 * 1024
MAX_DOCX_ENTRIES = 1000
OCR_TIMEOUT_SECONDS = 30


class DocumentUnavailable(ValueError):
    """The document could not be parsed within the indexing limits."""


@dataclass(frozen=True)
class Passage:
    text: str
    location: str


@dataclass(frozen=True)
class ExtractedDocument:
    passages: tuple[Passage, ...]
    partial: bool


@dataclass
class _Extraction:
    passages: list[Passage] = field(default_factory=list)
    partial: bool = False
    remaining_chars: int = MAX_DOCUMENT_CHARS
    remaining_ocr: int = MAX_OCR_IMAGES
    page_limit: int = MAX_PDF_PAGES

    def full(self) -> bool:
        return self.remaining_chars <= 0 or len(self.passages) >= MAX_PASSAGES

    def add(self, text: str, location: str | Callable[[int, int], str]) -> None:
        if len(text) > self.remaining_chars:
            text = text[: self.remaining_chars]
            self.partial = True
        if not any(char.isalnum() for char in text):
            return

        # Postgres text disallows NULs. Replace them without shifting source offsets.
        text = text.replace("\x00", " ")
        self.remaining_chars -= len(text)
        for start, end in passage_spans(text):
            if len(self.passages) >= MAX_PASSAGES:
                self.partial = True
                break
            label = location(start, end) if callable(location) else location
            self.passages.append(Passage(text[start:end], label))

    def ocr(self, image: Callable[[], bytes]) -> str:
        if not self.remaining_ocr:
            self.partial = True
            return ""

        self.remaining_ocr -= 1
        try:
            text = _run_ocr(image())
        except (ValueError, OSError, subprocess.SubprocessError):
            text = ""
        if not any(char.isalnum() for char in text):
            self.partial = True
            return ""
        return text


def supports_indexing(filename: str) -> bool:
    return PurePath(filename).suffix.lower() in SUPPORTED_EXTENSIONS


def _run_ocr(image: bytes) -> str:
    result = subprocess.run(
        [os.getenv("RAG_TESSERACT_EXECUTABLE") or "tesseract", "stdin", "stdout", "-l", "eng"],
        input=image,
        capture_output=True,
        check=True,
        timeout=OCR_TIMEOUT_SECONDS,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    return result.stdout.decode("utf-8", errors="replace").strip()


def _grayscale_png(image) -> bytes:
    from PIL import Image

    with image.convert("LA") as gray, BytesIO() as buffer:
        gray.thumbnail((MAX_OCR_SIDE, MAX_OCR_SIDE))
        with (
            Image.new("L", gray.size, "white") as flattened,
            gray.getchannel("A") as alpha,
        ):
            flattened.paste(gray, mask=alpha)
            flattened.save(buffer, "PNG", compress_level=1)
        return buffer.getvalue()


def _pdf_image(page) -> bytes:
    width, height = page.get_size()
    if not (
        math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0
    ):
        raise ValueError("Invalid page size.")
    scale = min(200 / 72, MAX_OCR_SIDE / max(width, height))
    with closing(page.render(scale=scale, grayscale=True, draw_annots=False)) as bitmap:
        with bitmap.to_pil() as image:
            return _grayscale_png(image)


def _extract_pdf(data: bytes, result: _Extraction) -> None:
    import pypdfium2 as pdfium

    from app.file_handling.thumbnails import PDFIUM_LOCK

    try:
        with PDFIUM_LOCK:
            document = pdfium.PdfDocument(data)
    except (pdfium.PdfiumError, ValueError) as exc:
        raise DocumentUnavailable("The PDF could not be opened.") from exc

    def render_ocr_page(index: int) -> bytes:
        with PDFIUM_LOCK, closing(document[index]) as page:
            return _pdf_image(page)

    try:
        with PDFIUM_LOCK:
            page_count = len(document)
        for index in range(min(page_count, result.page_limit)):
            if result.full():
                result.partial = True
                break
            try:
                with (
                    PDFIUM_LOCK,
                    closing(document[index]) as page,
                    closing(page.get_textpage()) as text_page,
                ):
                    character_count = text_page.count_chars()
                    limit = result.remaining_chars
                    if character_count > limit:
                        text = text_page.get_text_range(0, limit)
                        result.partial = True
                    else:
                        text = text_page.get_text_bounded()

                if sum(char.isalnum() for char in text) < MIN_PDF_TEXT_CHARS:
                    recovered = result.ocr(lambda: render_ocr_page(index))
                    if recovered:
                        native = text.strip()
                        text = f"{native}\n{recovered}" if native not in recovered else recovered
            except (pdfium.PdfiumError, ValueError):
                result.partial = True
                continue
            result.add(text, f"page {index + 1}")
        result.partial |= page_count > result.page_limit
    finally:
        with PDFIUM_LOCK:
            document.close()


def _docx_image(data: bytes) -> bytes:
    from PIL import Image

    try:
        with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError("Embedded image is too large.")
            return _grayscale_png(image)
    except Image.DecompressionBombError as exc:
        raise ValueError("Embedded image is too large.") from exc


def _docx_images(paragraph, result: _Extraction, location: str) -> None:
    from docx.oxml.ns import qn

    for index, blip in enumerate(paragraph._p.xpath(".//wp:inline//a:blip"), 1):
        image_part = paragraph.part.related_parts.get(blip.get(qn("r:embed")))
        if image_part is None or image_part.content_type not in {
            "image/png",
            "image/jpeg",
        }:
            result.partial = True
            continue
        label = f"{location}, image {index}"
        result.add(result.ocr(lambda: _docx_image(image_part.blob)), label)
        if result.full():
            return


def _check_docx_archive(data: bytes) -> None:
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if (
            len(entries) > MAX_DOCX_ENTRIES
            or sum(item.file_size for item in entries) > MAX_DOCX_EXPANSION
        ):
            raise DocumentUnavailable(
                "The Word document expands beyond the indexing limits."
            )
        if any(item.flag_bits & 1 for item in entries):
            raise DocumentUnavailable("The Word document is encrypted.")


def _extract_docx(data: bytes, result: _Extraction) -> None:
    from docx import Document
    from docx.table import _Cell
    from docx.text.paragraph import Paragraph
    from lxml.etree import XMLSyntaxError

    try:
        _check_docx_archive(data)
        document = Document(BytesIO(data))
    except DocumentUnavailable:
        raise
    except (BadZipFile, EOFError, KeyError, OSError, ValueError, XMLSyntaxError) as exc:
        raise DocumentUnavailable("The Word document could not be opened.") from exc

    paragraph_number = 0
    table_number = 0
    for block in document.iter_inner_content():
        if result.full():
            result.partial = True
            break
        if isinstance(block, Paragraph):
            paragraph_number += 1
            label = f"paragraph {paragraph_number}"
            result.add(block.text, label)
            _docx_images(block, result, label)
            continue

        table_number += 1
        for row_number, row in enumerate(block.rows, 1):
            if result.full():
                result.partial = True
                break
            # Iterate physical cells so huge declared merge spans cannot expand the row.
            cells = [_Cell(element, block) for element in row._tr.tc_lst]
            label = f"table {table_number}, row {row_number}"
            result.add(" | ".join(cell.text for cell in cells), label)
            for cell_number, cell in enumerate(cells, 1):
                for paragraph in cell.paragraphs:
                    _docx_images(paragraph, result, f"{label}, cell {cell_number}")


def _extract_text(data: bytes, result: _Extraction) -> None:
    try:
        encoding = (
            "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        )
        text = data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as exc:
        raise DocumentUnavailable(
            "The text file must use UTF-8 or UTF-16 with a byte-order mark."
        ) from exc
    if "\x00" in text:
        raise DocumentUnavailable("The file does not contain plain text.")

    newlines = [
        index for index, char in enumerate(text[:MAX_DOCUMENT_CHARS]) if char == "\n"
    ]

    def location(start: int, end: int) -> str:
        first = bisect_left(newlines, start) + 1
        last = bisect_left(newlines, end - 1) + 1
        return f"line {first}" if first == last else f"lines {first}–{last}"

    result.add(text, location)


def extract_document(filename: str, data: bytes, *, preview: bool = False) -> ExtractedDocument:
    if not supports_indexing(filename) or len(data) > MAX_DOCUMENT_BYTES:
        raise DocumentUnavailable(
            "The document format or size is outside the indexing limits."
        )

    result = (
        _Extraction(remaining_chars=4_000, remaining_ocr=0, page_limit=5)
        if preview else _Extraction()
    )
    suffix = PurePath(filename).suffix.lower()
    if suffix == ".pdf":
        _extract_pdf(data, result)
    elif suffix == ".docx":
        _extract_docx(data, result)
    else:
        _extract_text(data, result)
    return ExtractedDocument(tuple(result.passages), result.partial)
