"""기준팩: 기준 문서 목록(manifest), 조문 텍스트, 탐지 규칙, 판정 정책."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from app.detectors.rules import Rule, RuleError

PURPOSE_VERDICTS = {"가능", "조건부", "불가"}
GRADE_KEYS = ["O", "S?", "S", "C"]
STATUSES = {"시행", "시행예정", "개정안", "폐지"}
USAGES = {"판별기준", "참고", "미사용"}


@dataclass
class Document:
    id: str
    title: str
    issuer: str
    kind: str
    status: str
    usage: str
    source: str
    segmenter: str
    number: str = ""
    effective_date: date | None = None
    note: str = ""

    def in_force(self, on: date) -> bool:
        if self.status in ("개정안", "폐지"):
            return False
        return self.effective_date is None or self.effective_date <= on


class CriteriaPack:
    def __init__(self, root: Path):
        self.root = Path(root)
        manifest = yaml.safe_load((self.root / "manifest.yaml").read_text(encoding="utf-8"))
        self.version: str = str(manifest["version"])
        self.documents: dict[str, Document] = {}
        for d in manifest["documents"]:
            doc = Document(**d)
            if isinstance(doc.effective_date, str):
                doc.effective_date = date.fromisoformat(doc.effective_date)
            self.documents[doc.id] = doc
        self.policy: dict = yaml.safe_load((self.root / "policy.yaml").read_text(encoding="utf-8"))
        self.rule_errors: list[str] = []
        self.rules: list[Rule] = []
        for path in sorted((self.root / "rules").glob("*.yaml")):
            for raw in yaml.safe_load(path.read_text(encoding="utf-8")) or []:
                try:
                    self.rules.append(Rule.from_dict(raw))
                except RuleError as exc:
                    self.rule_errors.append(f"{path.name}: {exc}")
        names_path = self.root / "names.yaml"
        self.names: dict | None = (yaml.safe_load(names_path.read_text(encoding="utf-8"))
                                   if names_path.exists() else None)
        context_path = self.root / "context.yaml"
        self.context: dict | None = (yaml.safe_load(context_path.read_text(encoding="utf-8"))
                                     if context_path.exists() else None)
        self.clauses: dict[str, dict] = {}
        self.lock: dict = {}
        build = self.root / "build"
        if (build / "clauses.jsonl").exists():
            with open(build / "clauses.jsonl", encoding="utf-8") as f:
                for line in f:
                    clause = json.loads(line)
                    self.clauses[clause["id"]] = clause
        if (build / "pack.lock.json").exists():
            self.lock = json.loads((build / "pack.lock.json").read_text(encoding="utf-8"))

    @property
    def built(self) -> bool:
        return bool(self.clauses)

    @classmethod
    def latest(cls, criteria_dir: Path) -> "CriteriaPack":
        packs = sorted(p for p in Path(criteria_dir).iterdir() if (p / "manifest.yaml").exists())
        if not packs:
            raise FileNotFoundError(f"기준팩이 없음: {criteria_dir}")
        return cls(packs[-1])

    # ------------------------------------------------------------ 근거 조회
    def describe_ref(self, basis: dict) -> str:
        """근거 참조를 사람이 읽는 문구로 바꾼다. 예: 한국환경공단 사이버보안 업무지침 개정(안) 제14조 제2항제9호"""
        doc_id, _, clause = basis["ref"].partition("#")
        doc = self.documents.get(doc_id)
        parts = [doc.title if doc else doc_id]
        if clause:
            parts.append(clause)
        if basis.get("detail"):
            parts.append(basis["detail"])
        return " ".join(parts)

    def _ref_errors(self, where: str, basis_list: list[dict]) -> list[str]:
        errors = []
        for basis in basis_list:
            ref = basis.get("ref", "")
            doc_id, _, clause = ref.partition("#")
            doc = self.documents.get(doc_id)
            if doc is None:
                errors.append(f"{where}: 근거 문서 '{doc_id}'가 기준 목록에 없음")
            elif doc.usage == "미사용":
                errors.append(f"{where}: 근거 문서 '{doc_id}'는 판별 미사용 문서임")
            elif clause and self.built and ref not in self.clauses:
                errors.append(f"{where}: 근거 조항 '{ref}'가 기준 문서에 없음")
        return errors

    def validate(self) -> list[str]:
        """기준팩의 일관성을 검사한다. 빈 목록이면 문제없음."""
        errors = list(self.rule_errors)
        ids = [r.id for r in self.rules]
        errors += [f"규칙 ID 중복: {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
        for doc in self.documents.values():
            if doc.status not in STATUSES:
                errors.append(f"문서 {doc.id}: 상태 '{doc.status}'")
            if doc.usage not in USAGES:
                errors.append(f"문서 {doc.id}: 용도 '{doc.usage}'")
        for rule in self.rules:
            errors += self._ref_errors(f"규칙 {rule.id}", rule.basis)
        if self.names:
            errors += self._ref_errors("이름 탐지 설정", self.names.get("basis") or [])
            public = self.names.get("public") or {}
            errors += self._ref_errors("직무상 공개 이름 설정", public.get("basis") or [])
            if public.get("roles") and not public.get("basis"):
                errors.append("직무상 공개 이름 설정: 근거(basis)가 없음")
            if self.names.get("grade") and not self.names.get("basis"):
                errors.append("이름 탐지 설정: 등급에 영향을 주려면 근거(basis)가 있어야 함")
            if not self.names.get("surnames"):
                errors.append("이름 탐지 설정: 성씨 목록이 비어 있음")
        for topic in (self.context or {}).get("topics") or []:
            where = f"문맥 판단 주제 {topic.get('id', '?')}"
            if not topic.get("basis"):
                errors.append(f"{where}: 근거(basis)가 없음")
            errors += self._ref_errors(where, topic.get("basis") or [])
            try:
                re.compile(topic.get("keywords", ""))
            except re.error as exc:
                errors.append(f"{where}: 낱말 정규식 오류 {exc}")
            if not topic.get("question"):
                errors.append(f"{where}: 질문(question)이 없음")
        for purpose in self.policy.get("purposes", []):
            where = f"정책 {purpose.get('id')}"
            verdicts = purpose.get("verdict", {})
            for grade in GRADE_KEYS:
                if verdicts.get(grade) not in PURPOSE_VERDICTS:
                    errors.append(f"{where}: 등급 {grade}의 판정이 없거나 잘못됨")
            errors += self._ref_errors(where, purpose.get("basis", []))
        known = set(ids)
        for rid in self.policy.get("halt_rules", []):
            if rid not in known:
                errors.append(f"정책 halt_rules: 규칙 '{rid}' 없음")
        return errors

    def criteria_notes(self, on: date) -> list[str]:
        """판정일 기준으로 시행 중이 아닌 기준 문서를 알린다."""
        notes = []
        for doc in self.documents.values():
            if doc.usage != "판별기준":
                continue
            if doc.status == "개정안":
                notes.append(f"「{doc.title}」은 확정 전 개정안임")
            elif doc.effective_date and doc.effective_date > on:
                notes.append(f"「{doc.title}」은 {doc.effective_date.isoformat()} 시행 예정 판본임")
        return notes
