"""HWPX(한글 개방형 문서) 추출."""
from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree as ET

from app.models import (PART_BODY, PART_COMMENT, PART_HEADER, PART_METADATA,
                        ExtractResult, Segment)

_SECTION = re.compile(r"Contents/section(\d+)\.xml$")
_HEADER_TAGS = {"header", "footer"}
_COMMENT_TAGS = {"memo", "hiddenComment", "footNote", "endNote"}
_NOTE_LABELS = {"footNote": "각주", "endNote": "미주", "memo": "메모", "hiddenComment": "숨은 설명"}
_IMAGE = re.compile(r"BinData/.+\.(jpe?g|png|bmp|gif|tiff?|wmf|emf)$", re.I)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def extract(name: str, data: bytes) -> ExtractResult:
    result = ExtractResult(name, "hwpx")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if any(i.flag_bits & 0x1 for i in z.infolist()):
            result.status, result.reason = "failed", "암호가 설정된 문서"
            return result
        sections = sorted((n for n in names if _SECTION.search(n)),
                          key=lambda n: int(_SECTION.search(n).group(1)))
        for sec_no, sec_name in enumerate(sections, 1):
            root = ET.fromstring(z.read(sec_name))
            _walk(root, sec_no, result)
        images = sum(1 for n in names if _IMAGE.search(n))
        if images:
            result.warnings.append(f"문서에 들어 있는 그림 {images}개의 내용은 읽지 않음(문자 인식 미지원). "
                                   "그림 속 글자·서명·신분증 사본 등은 직접 확인 필요")
        if "Contents/content.hpf" in names:
            _metadata(ET.fromstring(z.read("Contents/content.hpf")), result)
    if not sections:
        result.status, result.reason = "failed", "본문 구역을 찾을 수 없음"
    return result


def _walk(root: ET.Element, sec_no: int, result: ExtractResult) -> None:
    counter = 0
    tables = 0

    def visit(el: ET.Element, part: str, cell: tuple | None, ctx: dict | None, note: str = "") -> None:
        nonlocal counter, tables
        tag = _local(el.tag)
        if tag in _HEADER_TAGS:
            part = PART_HEADER
        elif tag in _COMMENT_TAGS:
            part = PART_COMMENT
            note = f" ({_NOTE_LABELS[tag]})"
        if tag == "equation":                      # 수식은 한글 수식 편집기의 식 문자열로 들어 있다
            script = " ".join("".join(c.itertext()).strip() for c in el if _local(c.tag) == "script")
            if script.strip():
                result.segments.append(
                    Segment(script.strip(), f"구역 {sec_no} 문단 {counter} 수식{note}", part, cell=cell))
            return
        if tag == "tbl":
            tables += 1
            ctx = {"table": sec_no * 10_000 + tables, "row": -1, "col": -1}
            cell = None
        elif tag == "tr" and ctx is not None:
            ctx["row"] += 1
            ctx["col"] = -1
        elif tag == "tc" and ctx is not None:
            ctx["col"] += 1
            row, col = ctx["row"], ctx["col"]
            for child in el:                       # 병합 칸이 있어도 맞도록 문서에 적힌 좌표를 우선한다
                if _local(child.tag) == "cellAddr":
                    row = int(child.get("rowAddr", row))
                    col = int(child.get("colAddr", col))
            cell = (ctx["table"], row, col)
        if tag == "p":
            counter += 1
            # 이 문단에 직접 속한 글자만 모은다(표 안의 문단은 따로 방문한다).
            text = "".join("".join(t.itertext())
                           for run in el if _local(run.tag) == "run"
                           for t in run if _local(t.tag) == "t")
            if text.strip():
                result.segments.append(
                    Segment(text.strip(), f"구역 {sec_no} 문단 {counter}{note}", part, cell=cell))
        for child in el:
            visit(child, part, cell, ctx, note)

    visit(root, PART_BODY, None, None)


def _metadata(root: ET.Element, result: ExtractResult) -> None:
    for el in root.iter():
        tag = _local(el.tag)
        value = (el.text or "").strip()
        if not value:
            continue
        if tag == "meta":
            key = el.get("name") or ""
        elif tag in ("title", "creator", "subject", "description", "publisher"):
            key = tag
        else:
            continue
        if key:
            result.metadata[key] = value
    for key, value in result.metadata.items():
        result.segments.append(Segment(value, f"문서 속성 '{key}'", PART_METADATA))
