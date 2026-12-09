"""HWP(바이너리, 5.x) 추출.

한글 문서 파일 형식 5.0 공개 규격에 따라 BodyText 스트림의 문단 텍스트
레코드(HWPTAG_PARA_TEXT)를 읽는다.
"""
from __future__ import annotations

import io
import struct
import zlib

import olefile

from app.models import PART_METADATA, ExtractResult, Segment

HWPTAG_PARA_TEXT = 16 + 51
# 뒤에 추가 정보가 붙어 8글자(16바이트)를 차지하는 제어 문자
_WIDE_CONTROLS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def parse_para_text(payload: bytes) -> str:
    """PARA_TEXT 레코드(UTF-16LE + 제어 문자)를 일반 문자열로 바꾼다."""
    out: list[str] = []
    i, n = 0, len(payload) - 1
    while i < n:
        code = payload[i] | (payload[i + 1] << 8)
        if code in _WIDE_CONTROLS:
            if code == 9:
                out.append("\t")
            i += 16
            continue
        if code < 32:
            if code in (10, 13):
                out.append("\n")
            i += 2
            continue
        out.append(chr(code))
        i += 2
    # 서러게이트 쌍을 정상 문자로 합친다.
    return "".join(out).encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def iter_records(stream: bytes):
    pos, size = 0, len(stream)
    while pos + 4 <= size:
        header = struct.unpack_from("<I", stream, pos)[0]
        pos += 4
        tag, length = header & 0x3FF, (header >> 20) & 0xFFF
        if length == 0xFFF:
            if pos + 4 > size:
                return
            length = struct.unpack_from("<I", stream, pos)[0]
            pos += 4
        yield tag, stream[pos:pos + length]
        pos += length


def extract(name: str, data: bytes) -> ExtractResult:
    result = ExtractResult(name, "hwp")
    with olefile.OleFileIO(io.BytesIO(data)) as ole:
        header = ole.openstream("FileHeader").read()
        flags = struct.unpack_from("<I", header, 36)[0]
        compressed, password, distribution = flags & 1, flags & 2, flags & 4
        if password:
            result.status, result.reason = "failed", "암호가 설정된 문서"
            return result
        if distribution:
            result.status, result.reason = "failed", "배포용(열람 제한) 문서는 내용을 읽을 수 없음"
            return result
        sections = sorted((e for e in ole.listdir() if e[0] == "BodyText"),
                          key=lambda e: int("".join(c for c in e[-1] if c.isdigit()) or 0))
        for sec_no, entry in enumerate(sections, 1):
            raw = ole.openstream(entry).read()
            if compressed:
                raw = zlib.decompress(raw, -15)
            para = 0
            for tag, payload in iter_records(raw):
                if tag != HWPTAG_PARA_TEXT:
                    continue
                para += 1
                text = parse_para_text(payload).strip()
                if text:
                    result.segments.append(Segment(text, f"구역 {sec_no} 문단 {para}"))
        _metadata(ole, result)
    if not sections:
        result.status, result.reason = "failed", "본문 구역을 찾을 수 없음"
    return result


_PROPS = {2: "title", 3: "subject", 4: "author", 5: "keywords", 6: "comments", 8: "last_saved_by"}


def _metadata(ole: olefile.OleFileIO, result: ExtractResult) -> None:
    stream = "\x05HwpSummaryInformation"
    if not ole.exists(stream):
        return
    try:
        props = ole.getproperties(stream)
    except Exception:
        result.warnings.append("문서 속성을 읽지 못함")
        return
    for pid, key in _PROPS.items():
        value = props.get(pid)
        if isinstance(value, bytes):
            value = value.decode("utf-16-le", "ignore")
        if isinstance(value, str) and value.strip("\x00 "):
            value = value.strip("\x00 ")
            result.metadata[key] = value
            result.segments.append(Segment(value, f"문서 속성 '{key}'", PART_METADATA))
