from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from app.file_handling.preview import preview_file
from app.file_handling.xlsx_preview import MAX_MEMBER_BYTES


def _workbook(relationships: str, worksheet: str) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns:r="urn:relationships"><sheets>'
            '<sheet name="Holdings" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr("xl/_rels/workbook.xml.rels", relationships)
        archive.writestr("xl/worksheets/sheet1.xml", worksheet)
    return output.getvalue()


def test_xlsx_preview_keeps_column_positions_and_uses_cached_formula_values():
    data = _workbook(
        '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        '<worksheet><sheetData><row r="2">'
        '<c r="A2" t="inlineStr"><is><t>TCS</t></is></c>'
        '<c r="C2"><f>10*2</f><v>999</v></c>'
        '</row></sheetData></worksheet>',
    )
    result = preview_file("holdings.xlsx", "application/octet-stream", data, offset=0)
    assert result["sheets"] == ["Holdings"]
    assert result["rows"] == [{"row": "2", "cells": ["TCS", "", "999"]}]


def test_xlsx_preview_skips_external_relationships_and_oversized_xml():
    external = _workbook(
        '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml" '
        'TargetMode="External"/></Relationships>',
        "<worksheet/>",
    )
    oversized = _workbook(
        '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        "<worksheet><!--" + "X" * MAX_MEMBER_BYTES + "--></worksheet>",
    )
    for data in (external, oversized):
        result = preview_file("holdings.xlsx", "application/octet-stream", data, offset=0)
        assert "note" in result
        assert "rows" not in result
