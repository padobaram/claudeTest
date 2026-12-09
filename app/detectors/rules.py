"""기준팩의 YAML 규칙으로 탐지하는 규칙 탐지기."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.detectors.masking import MASKERS
from app.detectors.validators import VALIDATORS
from app.models import (PART_BODY, PART_COMMENT, PART_HEADER, PART_HIDDEN,
                        PART_METADATA, ExtractResult, Finding)

DEFAULT_SCOPE = [PART_BODY, PART_HEADER, PART_COMMENT, PART_HIDDEN]
ALL_PARTS = DEFAULT_SCOPE + [PART_METADATA]
MARKING_MAX_CHARS = 40
MAX_FINDINGS_PER_RULE = 200
GRADES = {"C", "S", None}


class RuleError(ValueError):
    pass


@dataclass
class Rule:
    id: str
    category: str
    name: str
    pattern: re.Pattern
    grade: str | None
    basis: list[dict]
    validator: str = "always"
    mask: str = "partial"
    scope: list[str] = field(default_factory=lambda: list(DEFAULT_SCOPE))
    where: str = "any"                  # any | marking(짧은 독립 줄에서만)
    context: re.Pattern | None = None   # 앞쪽 가까이에 있어야 하는 낱말
    context_window: int = 30
    exclude: re.Pattern | None = None
    location: re.Pattern | None = None  # 세그먼트 위치가 이 꼴일 때만 적용

    @classmethod
    def from_dict(cls, d: dict) -> "Rule":
        try:
            rule = cls(
                id=d["id"], category=d["category"], name=d["name"],
                pattern=re.compile(d["pattern"]),
                grade=d.get("grade"), basis=list(d.get("basis") or []),
                validator=d.get("validator", "always"), mask=d.get("mask", "partial"),
                scope=list(d.get("scope") or DEFAULT_SCOPE), where=d.get("where", "any"),
                context=re.compile(d["context"]) if d.get("context") else None,
                context_window=int(d.get("context_window", 30)),
                exclude=re.compile(d["exclude"]) if d.get("exclude") else None,
                location=re.compile(d["location"]) if d.get("location") else None,
            )
        except KeyError as exc:
            raise RuleError(f"규칙 {d.get('id', '?')}: 필수 항목 {exc} 없음") from exc
        except re.error as exc:
            raise RuleError(f"규칙 {d.get('id', '?')}: 정규식 오류 {exc}") from exc
        if rule.validator not in VALIDATORS:
            raise RuleError(f"규칙 {rule.id}: 알 수 없는 검증식 '{rule.validator}'")
        if rule.mask not in MASKERS:
            raise RuleError(f"규칙 {rule.id}: 알 수 없는 마스킹 '{rule.mask}'")
        if rule.grade not in GRADES:
            raise RuleError(f"규칙 {rule.id}: 등급은 C, S 또는 비움이어야 함")
        if rule.where not in ("any", "marking"):
            raise RuleError(f"규칙 {rule.id}: where는 any 또는 marking")
        if set(rule.scope) - set(ALL_PARTS):
            raise RuleError(f"규칙 {rule.id}: 알 수 없는 scope {rule.scope}")
        if rule.grade and not rule.basis:
            raise RuleError(f"규칙 {rule.id}: 등급에 영향을 주는 규칙은 근거(basis)가 있어야 함")
        return rule


class RuleDetector:
    name = "rules"

    def __init__(self, rules: list[Rule]):
        self.rules = rules

    def detect(self, extracted: ExtractResult) -> list[Finding]:
        findings: list[Finding] = []
        counts: dict[str, int] = {}
        seen: set[tuple] = set()
        for seg in extracted.segments:
            for rule in self.rules:
                if seg.part not in rule.scope:
                    continue
                if rule.location and not rule.location.search(seg.location):
                    continue
                if rule.where == "marking":
                    if not any(len(line.strip()) <= MARKING_MAX_CHARS and rule.pattern.search(line)
                               for line in seg.text.splitlines()):
                        continue
                for m in rule.pattern.finditer(seg.text):
                    raw = m.group(0)
                    if rule.where == "marking" and not _in_short_line(seg.text, m.start()):
                        continue
                    if rule.exclude and rule.exclude.search(raw):
                        continue
                    if rule.context:
                        before = seg.text[max(0, m.start() - rule.context_window):m.start()]
                        if not rule.context.search(before):
                            continue
                    ok, certainty = VALIDATORS[rule.validator](raw)
                    if not ok:
                        continue
                    masked = MASKERS[rule.mask](raw)
                    key = (rule.id, seg.location, masked)
                    if key in seen:
                        continue
                    seen.add(key)
                    counts[rule.id] = counts.get(rule.id, 0) + 1
                    if counts[rule.id] > MAX_FINDINGS_PER_RULE:
                        continue
                    findings.append(Finding(
                        rule_id=rule.id, category=rule.category, name=rule.name,
                        grade=rule.grade, certainty=certainty, basis=rule.basis,
                        location=seg.location, part=seg.part, masked=masked))
        self.last_counts = counts
        return findings


def _in_short_line(text: str, pos: int) -> bool:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    line = text[start:end if end != -1 else len(text)]
    return len(line.strip()) <= MARKING_MAX_CHARS
