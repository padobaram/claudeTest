"""검토 파이프라인: 추출 → 탐지 → 등급·판정 → 기록."""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from pathlib import Path

from app import __version__
from app.audit.store import AuditStore
from app.criteria.pack import CriteriaPack
from app.detectors.names import NameDetector
from app.detectors.rules import RuleDetector
from app.extractors import extract_bytes
from app.models import STATUS_FAILED, STATUS_OK, ExtractResult, Finding
from app.verdict.engine import decide

MODE_RULES_ONLY = "기본 모드(지침 기반 검토)"
MODE_WITH_LLM = "옵션 모드(지침 기반 검토 + 언어모델 추가 검토, {mode}, 모델 {model})"


def _leaves(result: ExtractResult, prefix: str = ""):
    """압축파일이면 내부 파일들을, 아니면 자기 자신을 돌려준다."""
    if not result.children:
        yield prefix, result
        return
    for child in result.children:
        yield from _leaves(child, f"{prefix}{child.name}" if not child.children
                           else f"{prefix}{child.name}/")


def review_bytes(name: str, data: bytes, pack: CriteriaPack, path: str = "",
                 store: AuditStore | None = None, now: datetime | None = None,
                 context=None) -> dict:
    """context: 문맥 판단기(ContextDetector). 없으면 규칙 전용으로 검토한다."""
    now = now or datetime.now().astimezone()
    extracted = extract_bytes(name, data)
    detectors = [RuleDetector(pack.rules)]
    if pack.names:
        detectors.append(NameDetector(pack.names))

    findings: list[Finding] = []
    counts: dict[str, int] = {}
    llm_notes: list[str] = []
    llm_failed = False
    members = []
    is_archive = bool(extracted.children)
    for member, leaf in _leaves(extracted):
        leaf_findings: list[Finding] = []
        for detector in detectors:
            leaf_findings += detector.detect(leaf)
            for rid, n in detector.last_counts.items():
                counts[rid] = counts.get(rid, 0) + n
        if context is not None and not llm_failed:
            try:
                leaf_findings += context.detect(leaf)
                for rid, n in context.last_counts.items():
                    counts[rid] = counts.get(rid, 0) + n
                llm_notes += context.notes
            except Exception as exc:       # 언어모델 오류가 규칙 검토 결과까지 잃게 하지 않는다
                llm_failed = True
                llm_notes.append(f"문맥 판단 중 오류가 나서 규칙 검토만 반영함: {exc}")
        for f in leaf_findings:
            f.member = member if is_archive else ""
        findings += leaf_findings
        if is_archive:
            members.append({"name": member, "format": leaf.format, "status": leaf.status,
                            "reason": leaf.reason, "findings": len(leaf_findings)})

    status, reason = extracted.status, extracted.reason
    if is_archive and all(l.status == STATUS_FAILED for _, l in _leaves(extracted)):
        status = STATUS_FAILED
    decision = decide(findings, pack.policy, status, reason, counts)

    warnings = list(extracted.warnings)
    for _, leaf in _leaves(extracted):
        if leaf is not extracted:
            warnings += [f"{leaf.name}: {w}" for w in leaf.warnings]

    if context is not None and not llm_failed:
        mode = MODE_WITH_LLM.format(mode=context.mode, model=getattr(context.backend, "name", "?"))
    else:
        mode = MODE_RULES_ONLY
    review = {
        "review_id": str(uuid.uuid4()),
        "reviewed_at": now.isoformat(timespec="seconds"),
        "app_version": __version__,
        "criteria_version": pack.version,
        "mode": mode,
        "file": {"name": name, "path": path, "size": len(data), "format": extracted.format,
                 "sha256": hashlib.sha256(data).hexdigest(),
                 "extract_status": status, "extract_reason": reason,
                 "chars": sum(l.char_count() for _, l in _leaves(extracted))},
        "grade": decision["grade"],
        "grade_name": decision["grade_name"],
        "verdicts": decision["verdicts"],
        "notes": decision["notes"] + llm_notes,
        "criteria_notes": pack.criteria_notes(now.date()),
        "aggregation_basis": decision.get("aggregation_basis", []),
        "findings": [f.to_dict() for f in findings],
        "finding_counts": counts,
        "members": members,
        "warnings": warnings,
        "second_review": None,       # 2차(인터넷) 검토는 아직 구현 전
        "confirmation": None,        # 담당자 최종 확인(추후 입력)
    }
    if store is not None:
        review["record_hash"] = store.append(review)
    return review


def review_file(path: str | Path, pack: CriteriaPack, store: AuditStore | None = None,
                context=None) -> dict:
    path = Path(path)
    return review_bytes(path.name, path.read_bytes(), pack, str(path.resolve()), store, context=context)
