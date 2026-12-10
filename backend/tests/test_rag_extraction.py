from io import BytesIO

import pytest
from docx import Document
from PIL import Image, ImageDraw
from tokenizers import Tokenizer, models, pre_tokenizers

from app.rag import extraction


@pytest.fixture(autouse=True)
def use_test_tokenizer(monkeypatch, tmp_path):
    tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0, "[PAD]": 1}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.BertPreTokenizer()
    tokenizer.enable_truncation(128)
    tokenizer.enable_padding(length=128, pad_id=1)
    tokenizer.save(str(tmp_path / "tokenizer.json"))
    monkeypatch.setenv("RAG_MODEL_DIR", str(tmp_path))


def make_pdf(*page_contents: bytes) -> bytes:
    pages = " ".join(f"{4 + index * 2} 0 R" for index in range(len(page_contents)))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{pages}] /Count {len(page_contents)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for index, content in enumerate(page_contents):
        stream_id = 5 + index * 2
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 144 144] "
            b"/Resources << /Font << /F1 3 0 R >> >> "
            + f"/Contents {stream_id} 0 R >>".encode()
        )
        objects.append(f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream")

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    pdf.extend("".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode())
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode()
    )
    return bytes(pdf)


def test_text_chunking_preserves_original_words_and_line_ranges():
    words = [f"word{number}" for number in range(300)]
    text = "\r\n".join(" ".join(words[start : start + 30]) for start in range(0, len(words), 30))

    result = extraction.extract_document("notes.MD", text.encode("utf-16"))

    assert not result.partial
    first, second = result.passages
    assert first.text.split() == words[:220]
    assert second.text.split() == words[190:]
    assert first.location == "lines 1–8"
    assert second.location == "lines 7–10"


def test_pdf_reads_native_text_and_uses_ocr_for_sparse_pages(monkeypatch):
    native = b"BT /F1 4 Tf 10 100 Td (Native searchable text contains the quotation.) Tj ET"
    calls = []

    def fake_ocr(data):
        with Image.open(BytesIO(data)) as rendered:
            calls.append(rendered.size)
        return "The policy expires September 30."

    monkeypatch.setattr(extraction, "_run_ocr", fake_ocr)
    result = extraction.extract_document("report.pdf", make_pdf(native, b""))

    assert [(passage.location, passage.text) for passage in result.passages] == [
        ("page 1", "Native searchable text contains the quotation."),
        ("page 2", "The policy expires September 30."),
    ]
    assert calls == [(400, 400)]
    assert not result.partial


def test_ocr_limit_and_empty_scan(monkeypatch):
    monkeypatch.setattr(extraction, "_pdf_image", lambda _: b"test-image")
    monkeypatch.setattr(extraction, "_run_ocr", lambda _: "OCR text")
    pages = [b""] * (extraction.MAX_OCR_IMAGES + 1)

    result = extraction.extract_document("scan.pdf", make_pdf(*pages))
    assert len(result.passages) == extraction.MAX_OCR_IMAGES
    assert result.partial

    monkeypatch.setattr(extraction, "_run_ocr", lambda _: "")
    blank = extraction.extract_document("blank.pdf", make_pdf(b""))
    assert not blank.passages


def test_docx_extracts_paragraphs_table_cells_and_inline_image(monkeypatch):
    docx = Document()
    docx.add_paragraph("The project starts in April.")
    table = docx.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Budget"
    table.cell(0, 1).text = "5000"
    image = BytesIO()
    with Image.new("RGBA", (24, 12)) as transparent:
        ImageDraw.Draw(transparent).rectangle((0, 0, 6, 6), fill="black")
        transparent.save(image, "PNG")
    image.seek(0)
    docx.add_picture(image)
    data = BytesIO()
    docx.save(data)

    def fake_ocr(image_data):
        with Image.open(BytesIO(image_data)) as rendered:
            assert rendered.getpixel((23, 11)) == 255
            assert rendered.getpixel((1, 1)) == 0
        return "Receipt total 5000"

    monkeypatch.setattr(extraction, "_run_ocr", fake_ocr)
    result = extraction.extract_document("project.docx", data.getvalue())

    assert not result.partial
    assert [(passage.location, passage.text) for passage in result.passages] == [
        ("paragraph 1", "The project starts in April."),
        ("table 1, row 1", "Budget | 5000"),
        ("paragraph 2, image 1", "Receipt total 5000"),
    ]


@pytest.mark.parametrize("filename", ["file.pdf", "file.docx", "file.txt", "file.xlsx"])
def test_non_document_bytes_report_unavailable(filename):
    with pytest.raises(extraction.DocumentUnavailable):
        extraction.extract_document(filename, b"\x00\x99")
