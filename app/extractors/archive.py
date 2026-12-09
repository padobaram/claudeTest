"""ZIP 압축파일: 내부 파일을 꺼내 각각 검토한다."""
from __future__ import annotations

import io
import zipfile

from app.models import STATUS_FAILED, STATUS_OK, STATUS_PARTIAL, ExtractResult

MAX_DEPTH = 3
MAX_MEMBERS = 1000
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_RATIO = 200  # 압축폭탄 방어


def member_name(info: zipfile.ZipInfo) -> str:
    """UTF-8 표시가 없는 항목은 한글 Windows에서 만든 것으로 보고 CP949로 복원한다."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp949")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def extract(name: str, data: bytes, depth: int = 0) -> ExtractResult:
    from app.extractors import extract_bytes

    result = ExtractResult(name, "zip")
    if depth >= MAX_DEPTH:
        result.status, result.reason = STATUS_FAILED, f"압축이 {MAX_DEPTH}단계를 넘게 중첩됨"
        return result
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if any(i.flag_bits & 0x1 for i in infos):
            result.status, result.reason = STATUS_FAILED, "암호가 설정된 압축파일"
            return result
        total = sum(i.file_size for i in infos)
        if len(infos) > MAX_MEMBERS or total > MAX_TOTAL_BYTES:
            result.status = STATUS_FAILED
            result.reason = f"압축파일이 너무 큼(파일 {len(infos):,}개, {total:,}바이트)"
            return result
        for info in infos:
            inner = member_name(info)
            if info.compress_size and info.file_size / info.compress_size > MAX_RATIO \
                    and info.file_size > 50 * 1024 * 1024:
                child = ExtractResult(inner, "unknown", STATUS_FAILED, reason="비정상적인 압축률")
            else:
                child = extract_bytes(inner, z.read(info), depth + 1)
            result.children.append(child)
    if not result.children:
        result.reason = "빈 압축파일"
    elif any(c.status != STATUS_OK for c in result.children):
        failed = [c.name for c in result.children if c.status != STATUS_OK]
        result.status = STATUS_PARTIAL
        result.reason = f"내부 파일 {len(result.children)}개 중 {len(failed)}개를 완전히 읽지 못함"
    return result
