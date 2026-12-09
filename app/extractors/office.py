"""DOCX / XLSX / PPTX 추출. 메모·숨김 요소·문서 속성을 함께 읽는다."""
from __future__ import annotations

import io
import zipfile
from xml.etree import ElementTree as ET

from app.models import (PART_BODY, PART_COMMENT, PART_HEADER, PART_HIDDEN,
                        PART_METADATA, STATUS_PARTIAL, ExtractResult, Segment)

MAX_CELLS = 500_000
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _core_properties(props, result: ExtractResult) -> None:
    for key in ("author", "last_modified_by", "title", "subject", "keywords", "comments", "category"):
        value = getattr(props, key, None)
        if isinstance(value, str) and value.strip():
            result.metadata[key] = value.strip()
            result.segments.append(Segment(value.strip(), f"문서 속성 '{key}'", PART_METADATA))


# ---------------------------------------------------------------- DOCX
def extract_docx(name: str, data: bytes) -> ExtractResult:
    import docx

    result = ExtractResult(name, "docx")
    document = docx.Document(io.BytesIO(data))
    for no, para in enumerate(document.paragraphs, 1):
        if para.text.strip():
            result.segments.append(Segment(para.text.strip(), f"문단 {no}"))
    for t_no, table in enumerate(document.tables, 1):
        for r_no, row in enumerate(table.rows, 1):
            cells = []
            for cell in row.cells:
                text = cell.text.strip()
                if text and (not cells or cells[-1] != text):  # 병합 셀 중복 제거
                    cells.append(text)
            if cells:
                result.segments.append(Segment(" | ".join(cells), f"표 {t_no} {r_no}행",
                                               cells=[c.text.strip() for c in row.cells]))
    for s_no, section in enumerate(document.sections, 1):
        for label, part in (("머리말", section.header), ("꼬리말", section.footer)):
            if part is None or part.is_linked_to_previous:
                continue
            text = "\n".join(p.text for p in part.paragraphs if p.text.strip())
            if text:
                result.segments.append(Segment(text, f"구역 {s_no} {label}", PART_HEADER))
    _core_properties(document.core_properties, result)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        if "word/comments.xml" in names:
            root = ET.fromstring(z.read("word/comments.xml"))
            for no, comment in enumerate(root.iter(f"{_W}comment"), 1):
                text = "".join(t.text or "" for t in comment.iter(f"{_W}t")).strip()
                if text:
                    result.segments.append(Segment(text, f"메모 {no}", PART_COMMENT))
        if "word/document.xml" in names:
            root = ET.fromstring(z.read("word/document.xml"))
            deleted = "".join(t.text or "" for t in root.iter(f"{_W}delText")).strip()
            if deleted:
                result.segments.append(Segment(deleted, "변경내용 추적(삭제된 글)", PART_HIDDEN))
    return result


# ---------------------------------------------------------------- XLSX
def extract_xlsx(name: str, data: bytes) -> ExtractResult:
    import openpyxl

    result = ExtractResult(name, "xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    cells_seen = 0
    for ws in wb.worksheets:
        part = PART_BODY if ws.sheet_state == "visible" else PART_HIDDEN
        label = ws.title if part == PART_BODY else f"{ws.title}(숨김)"
        for row in ws.iter_rows():
            values = []
            for cell in row:
                if cell.value is not None and str(cell.value).strip():
                    values.append(str(cell.value).strip())
                    cells_seen += 1
                if cell.comment is not None and cell.comment.text.strip():
                    result.segments.append(Segment(
                        cell.comment.text.strip(),
                        f"시트 '{label}' {cell.coordinate} 메모", PART_COMMENT))
            if values:
                row_part = part
                dim = ws.row_dimensions.get(row[0].row)
                if dim is not None and dim.hidden:
                    row_part = PART_HIDDEN
                result.segments.append(Segment(
                    " | ".join(values), f"시트 '{label}' {row[0].row}행", row_part,
                    cells=["" if c.value is None else str(c.value).strip() for c in row]))
            if cells_seen > MAX_CELLS:
                break
        if cells_seen > MAX_CELLS:
            result.status = STATUS_PARTIAL
            result.reason = f"셀이 {MAX_CELLS:,}개를 넘어 일부만 검토함"
            break
    result.metadata["data_rows"] = str(sum(1 for s in result.segments if s.part != PART_COMMENT))
    _core_properties(wb.properties, result)
    return result


# ---------------------------------------------------------------- PPTX
def _shape_texts(shapes):
    for shape in shapes:
        if shape.shape_type == 6 and hasattr(shape, "shapes"):  # 그룹
            yield from _shape_texts(shape.shapes)
            continue
        if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
            yield shape.text_frame.text.strip()
        if getattr(shape, "has_table", False):
            for row in shape.table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    yield " | ".join(cells)


def extract_pptx(name: str, data: bytes) -> ExtractResult:
    from pptx import Presentation

    result = ExtractResult(name, "pptx")
    prs = Presentation(io.BytesIO(data))
    for no, slide in enumerate(prs.slides, 1):
        hidden = slide._element.get("show") == "0"
        part = PART_HIDDEN if hidden else PART_BODY
        label = f"슬라이드 {no}" + ("(숨김)" if hidden else "")
        for text in _shape_texts(slide.shapes):
            result.segments.append(Segment(text, label, part))
        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                result.segments.append(Segment(notes, f"슬라이드 {no} 노트", PART_COMMENT))
    _core_properties(prs.core_properties, result)
    return result
