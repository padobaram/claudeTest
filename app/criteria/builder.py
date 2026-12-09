"""기준 원문 파일을 조문·쪽 단위로 나누어 기준팩 build/ 에 저장한다."""
from __future__ import annotations

import hashlib
import html
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path

from app.criteria.pack import CriteriaPack
from app.extractors import extract_bytes
from app.extractors.archive import member_name
from app.models import PART_METADATA, STATUS_FAILED

_ARTICLE = re.compile(r"^\s*(제\d+조(?:의\d+)?)\s*\(([^)]{1,60})\)")
_TOC = re.compile(r"[.·…]{4,}")
_ADDENDUM = re.compile(r"^\s*부\s*칙")
BLOCK_CHARS = 1500


def load_sources(sources: Path) -> dict[str, bytes]:
    """원문 폴더 또는 압축파일에서 {파일명: 내용}을 읽는다."""
    sources = Path(sources)
    files: dict[str, bytes] = {}
    if sources.is_dir():
        for p in sources.rglob("*"):
            if p.is_file():
                files[p.name] = p.read_bytes()
    else:
        with zipfile.ZipFile(sources) as z:
            for info in z.infolist():
                if not info.is_dir():
                    files[Path(member_name(info)).name] = z.read(info)
    return files


def segment_articles(doc_id: str, lines: list[str]) -> list[dict]:
    clauses: list[dict] = []
    current: dict | None = None
    prefix, addenda = "", 0
    seen: set[str] = set()
    for line in lines:
        line = html.unescape(line)
        if _TOC.search(line):          # 목차 줄
            continue
        if _ADDENDUM.match(line) and len(line.strip()) < 40:
            addenda += 1
            prefix = f"부칙{addenda}:"
            current = None
            continue
        m = _ARTICLE.match(line)
        if m:
            cid = f"{doc_id}#{prefix}{m.group(1)}"
            if cid in seen:            # 같은 조 번호가 다시 나오면 덮어쓰지 않고 구분한다
                n = 2
                while f"{cid}({n})" in seen:
                    n += 1
                cid = f"{cid}({n})"
            seen.add(cid)
            current = {"id": cid, "doc": doc_id, "label": f"{prefix}{m.group(1)}",
                       "title": m.group(2), "text": line.strip()}
            clauses.append(current)
        elif current is not None:
            current["text"] += "\n" + line.strip()
    return clauses


def segment_blocks(doc_id: str, lines: list[str]) -> list[dict]:
    clauses, buf, size = [], [], 0
    for line in lines:
        buf.append(line.strip())
        size += len(line)
        if size >= BLOCK_CHARS:
            clauses.append(_block(doc_id, len(clauses) + 1, buf))
            buf, size = [], 0
    if buf:
        clauses.append(_block(doc_id, len(clauses) + 1, buf))
    return clauses


def _block(doc_id: str, no: int, buf: list[str]) -> dict:
    return {"id": f"{doc_id}#b{no}", "doc": doc_id, "label": f"단락 {no}",
            "title": "", "text": "\n".join(buf)}


def build(pack_dir: Path, sources: Path) -> dict:
    pack = CriteriaPack(pack_dir)
    files = load_sources(sources)
    out_dir = Path(pack_dir) / "build"
    out_dir.mkdir(exist_ok=True)
    lock = {"version": pack.version, "built_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "documents": {}, "problems": []}
    all_clauses: list[dict] = []
    for doc in pack.documents.values():
        if doc.usage == "미사용":
            continue
        data = files.get(doc.source)
        if data is None:
            lock["problems"].append(f"{doc.id}: 원문 파일 '{doc.source}'을 찾을 수 없음")
            continue
        extracted = extract_bytes(doc.source, data)
        if extracted.status == STATUS_FAILED:
            lock["problems"].append(f"{doc.id}: 추출 실패 - {extracted.reason}")
            continue
        body = [s for s in extracted.segments if s.part != PART_METADATA]
        if doc.segmenter == "article":
            lines = [ln for s in body for ln in s.text.splitlines()]
            clauses = segment_articles(doc.id, lines)
        elif doc.segmenter == "page":
            clauses = [{"id": f"{doc.id}#p{i}", "doc": doc.id, "label": s.location,
                        "title": "", "text": s.text} for i, s in enumerate(body, 1)]
        else:
            clauses = segment_blocks(doc.id, [ln for s in body for ln in s.text.splitlines()])
        if not clauses:
            lock["problems"].append(f"{doc.id}: 나눌 수 있는 조문·단락이 없음")
        all_clauses += clauses
        lock["documents"][doc.id] = {
            "source": doc.source, "sha256": hashlib.sha256(data).hexdigest(),
            "clauses": len(clauses), "chars": sum(len(c["text"]) for c in clauses)}
    with open(out_dir / "clauses.jsonl", "w", encoding="utf-8") as f:
        for clause in all_clauses:
            f.write(json.dumps(clause, ensure_ascii=False) + "\n")
    (out_dir / "pack.lock.json").write_text(
        json.dumps(lock, ensure_ascii=False, indent=2), encoding="utf-8")
    return lock
