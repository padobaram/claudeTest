"""파일 형식을 내용(시그니처)으로 인식해 텍스트를 추출한다."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from app.models import STATUS_FAILED, ExtractResult

MAX_FILE_BYTES = 300 * 1024 * 1024

IMAGE_SIGNATURES = {
    b"\x89PNG\r\n\x1a\n": "png",
    b"\xff\xd8\xff": "jpeg",
    b"GIF8": "gif",
    b"BM": "bmp",
    b"II*\x00": "tiff",
    b"MM\x00*": "tiff",
}


def sniff(data: bytes) -> str:
    """파일 내용으로 형식을 판별한다. 확장자는 보지 않는다."""
    head = data[:8]
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _sniff_ole(data)
    if head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06"):
        return _sniff_zip(data)
    for sig, name in IMAGE_SIGNATURES.items():
        if head.startswith(sig):
            return name
    return "text" if _looks_like_text(data) else "unknown"


def _sniff_ole(data: bytes) -> str:
    import olefile

    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            if ole.exists("FileHeader"):
                return "hwp"
            if ole.exists("EncryptedPackage"):
                return "office-encrypted"
            return "ole-legacy"
    except Exception:
        return "unknown"


def _sniff_zip(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
    except zipfile.BadZipFile:
        return "unknown"
    if "Contents/content.hpf" in names or any(n.startswith("Contents/section") for n in names):
        return "hwpx"
    if "[Content_Types].xml" in names:
        if any(n.startswith("word/") for n in names):
            return "docx"
        if any(n.startswith("xl/") for n in names):
            return "xlsx"
        if any(n.startswith("ppt/") for n in names):
            return "pptx"
    return "zip"


def _looks_like_text(data: bytes) -> bool:
    if not data:
        return True
    sample = data[:4096]
    if sample.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        return True
    if b"\x00" in sample:
        return False
    control = sum(1 for b in sample if b < 9 or 13 < b < 32)
    return control / len(sample) < 0.02


def extract_path(path: str | Path) -> ExtractResult:
    path = Path(path)
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        return ExtractResult(path.name, "unknown", STATUS_FAILED,
                             reason=f"파일이 너무 큼({size:,}바이트)")
    return extract_bytes(path.name, path.read_bytes())


def extract_bytes(name: str, data: bytes, depth: int = 0) -> ExtractResult:
    fmt = sniff(data)
    try:
        return _dispatch(fmt, name, data, depth)
    except Exception as exc:  # 손상 파일 등. 검토는 멈추지 않고 판정 불가로 넘긴다.
        return ExtractResult(name, fmt, STATUS_FAILED,
                             reason=f"추출 중 오류: {type(exc).__name__}: {exc}")


def _dispatch(fmt: str, name: str, data: bytes, depth: int) -> ExtractResult:
    if fmt == "hwpx":
        from app.extractors import hwpx
        return hwpx.extract(name, data)
    if fmt == "hwp":
        from app.extractors import hwp
        return hwp.extract(name, data)
    if fmt == "pdf":
        from app.extractors import pdf
        return pdf.extract(name, data)
    if fmt in ("docx", "xlsx", "pptx"):
        from app.extractors import office
        return getattr(office, f"extract_{fmt}")(name, data)
    if fmt == "text":
        from app.extractors import text
        return text.extract(name, data)
    if fmt == "zip":
        from app.extractors import archive
        return archive.extract(name, data, depth)
    if fmt == "office-encrypted":
        return ExtractResult(name, fmt, STATUS_FAILED, reason="암호가 설정된 Office 문서")
    if fmt == "ole-legacy":
        return ExtractResult(name, fmt, STATUS_FAILED,
                             reason="구형 Office 형식(doc/xls/ppt)은 아직 지원하지 않음")
    if fmt in IMAGE_SIGNATURES.values():
        return ExtractResult(name, fmt, STATUS_FAILED,
                             reason="이미지 파일: 문자 인식(OCR) 기능은 아직 구현되지 않음")
    return ExtractResult(name, fmt, STATUS_FAILED,
                         reason="인식할 수 없는 형식(문서보안(DRM) 암호화 파일일 수 있음)")
