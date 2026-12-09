"""PDF 추출. 글자 층이 거의 없으면 스캔본으로 보고 부분 추출로 표시한다."""
from __future__ import annotations

import io

from pypdf import PdfReader

from app.models import PART_METADATA, STATUS_FAILED, STATUS_PARTIAL, ExtractResult, Segment

MIN_CHARS_PER_PAGE = 30


def extract(name: str, data: bytes) -> ExtractResult:
    result = ExtractResult(name, "pdf")
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            ok = reader.decrypt("")
        except Exception:
            ok = 0
        if not ok:
            result.status, result.reason = STATUS_FAILED, "암호가 설정된 PDF"
            return result
    pages = len(reader.pages)
    scanned = 0
    for no, page in enumerate(reader.pages, 1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception:
            text = ""
            result.warnings.append(f"{no}쪽 텍스트 추출 실패")
        if len(text) < MIN_CHARS_PER_PAGE:
            scanned += 1
        if text:
            result.segments.append(Segment(text, f"{no}쪽"))
    for key, value in (reader.metadata or {}).items():
        if isinstance(value, str) and value.strip():
            key = key.lstrip("/").lower()
            if key == "creator":      # PDF의 Creator는 사람이 아니라 작성 프로그램이다
                key = "creator_tool"
            result.metadata[key] = value.strip()
            result.segments.append(Segment(value.strip(), f"문서 속성 '{key}'", PART_METADATA))
    if pages == 0:
        result.status, result.reason = STATUS_FAILED, "쪽이 없는 PDF"
    elif scanned == pages:
        result.status = STATUS_FAILED
        result.reason = "글자를 추출할 수 없는 PDF(스캔본 추정): 문자 인식(OCR) 기능은 아직 구현되지 않음"
    elif scanned:
        result.status = STATUS_PARTIAL
        result.reason = f"전체 {pages}쪽 중 {scanned}쪽은 글자가 거의 없음(스캔·그림 쪽 추정)"
    return result
