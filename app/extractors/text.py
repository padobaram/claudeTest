"""일반 텍스트·CSV·소스코드 추출."""
from __future__ import annotations

from charset_normalizer import from_bytes

from app.models import STATUS_FAILED, ExtractResult, Segment

CHUNK_CHARS = 1000


def decode(data: bytes) -> str | None:
    for enc in ("utf-8-sig", "utf-16"):
        if enc == "utf-16" and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            continue
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("cp949")
    except UnicodeDecodeError:
        best = from_bytes(data).best()
        return str(best) if best is not None else None


def extract(name: str, data: bytes) -> ExtractResult:
    result = ExtractResult(name, "text")
    text = decode(data)
    if text is None:
        result.status, result.reason = STATUS_FAILED, "문자 인코딩을 판별할 수 없음"
        return result
    lines = text.splitlines()
    delimiter = {"csv": ",", "tsv": "\t"}.get(name.rsplit(".", 1)[-1].lower()) if "." in name else None
    if delimiter:
        _rows(result, text, delimiter)
        return result
    buf: list[str] = []
    start, size = 1, 0
    for no, line in enumerate(lines, 1):
        if not buf:
            start = no
        buf.append(line)
        size += len(line)
        if size >= CHUNK_CHARS:
            _flush(result, buf, start, no)
            buf, size = [], 0
    if buf:
        _flush(result, buf, start, len(lines))
    result.metadata["data_rows"] = str(len(lines))
    return result


def _flush(result: ExtractResult, buf: list[str], start: int, end: int) -> None:
    chunk = "\n".join(buf).strip()
    if chunk:
        loc = f"{start}행" if start == end else f"{start}~{end}행"
        result.segments.append(Segment(chunk, loc))


MAX_ROWS = 200_000


def _rows(result: ExtractResult, text: str, delimiter: str) -> None:
    """CSV·TSV는 한 줄을 한 세그먼트로 두고 칸 위치를 보존한다(열 제목으로 성명 열 등을 찾기 위함)."""
    import csv
    import io

    count = 0
    for no, row in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter), 1):
        cells = [c.strip() for c in row]
        if any(cells):
            count += 1
            result.segments.append(Segment(" | ".join(c for c in cells if c), f"{no}행", cells=cells))
        if count >= MAX_ROWS:
            result.status, result.reason = "partial", f"{MAX_ROWS:,}행까지만 검토함"
            break
    result.metadata["data_rows"] = str(count)
