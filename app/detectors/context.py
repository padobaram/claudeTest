"""문맥 판단기: 규칙으로 잡을 수 없는 기준을 로컬 언어모델에게 묻는다.

원칙
 - 언어모델에게는 "이 글이 아래 주제에 해당하는가"만 묻는다. 공개 가능 여부는 묻지 않는다.
 - 답은 정해진 JSON으로만 받고, 제시한 주제 번호가 아니거나 글에 없는 구절을 인용한 답은 버린다.
 - 탐지는 항상 '확인필요'로 기록한다. 탐지를 더할 뿐, 다른 탐지기의 결과를 지우거나 낮추지 않는다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.criteria.search import ClauseIndex
from app.detectors.masking import MASKERS
from app.models import PART_METADATA, ExtractResult, Finding

CHUNK_CHARS = 600
MODE_SELECTIVE = "선별"      # 주제 낱말이 있는 글만 묻는다
MODE_THOROUGH = "정밀"       # 모든 글을 묻는다

SYSTEM_PROMPT = (
    "당신은 공공기관 문서의 보안 검토를 돕는 보조자입니다. "
    "주어진 글이 제시된 주제에 해당하는지만 판단합니다. "
    "글에 실제로 적힌 내용만 근거로 삼고, 추측하지 않습니다. "
    "법령이나 규정을 일반적으로 설명하는 글, 제도 안내문, 이미 공개된 행사 안내는 해당하지 않습니다. "
    "해당하는 주제가 없으면 빈 목록으로 답합니다. JSON으로만 답합니다."
)

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "해당": {
            "type": "array",
            "maxItems": 4,
            "items": {
                "type": "object",
                "properties": {
                    "번호": {"type": "integer"},
                    "인용": {"type": "string", "maxLength": 60},
                    "이유": {"type": "string", "maxLength": 120},
                },
                "required": ["번호", "인용", "이유"],
            },
        }
    },
    "required": ["해당"],
}


VERIFY_SCHEMA = {
    "type": "object",
    "properties": {"판단": {"type": "string", "enum": ["해당", "해당없음"]}},
    "required": ["판단"],
}


def schema_for(count: int) -> dict:
    """번호를 제시한 주제 범위로 묶은 답 형식. 모델이 범위 밖 번호를 아예 쓸 수 없게 한다."""
    schema = json.loads(json.dumps(RESPONSE_SCHEMA))
    schema["properties"]["해당"]["items"]["properties"]["번호"]["enum"] = list(range(1, count + 1))
    schema["properties"]["해당"]["maxItems"] = min(4, count)
    return schema


@dataclass
class Topic:
    id: str
    category: str
    name: str
    question: str
    keywords: re.Pattern
    basis: list[dict]


@dataclass
class Chunk:
    text: str
    location: str
    part: str


def load_topics(config: dict) -> list[Topic]:
    return [Topic(t["id"], t["category"], t["name"], t["question"],
                  re.compile(t["keywords"]), list(t.get("basis") or []))
            for t in config.get("topics") or []]


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text)


class ContextDetector:
    name = "context"

    def __init__(self, config: dict, backend, index: ClauseIndex | None = None,
                 clauses: dict | None = None, mode: str = MODE_SELECTIVE,
                 max_chunks: int = 40, scrub_rules: list | None = None, retrieval_k: int | None = None):
        self.topics = load_topics(config)
        self.grade = config.get("grade", "S")
        self.certainty = config.get("certainty", "확인필요")
        self.backend = backend
        self.index = index
        self.clauses = clauses or {}
        self.mode = mode
        self.max_chunks = max_chunks
        self.scrub_rules = scrub_rules or []
        # 참고 기준 덧붙이기는 기본으로 끈다(소형 모델이 참고 문구를 글로 착각하는 사례가 실측됨)
        self.retrieval_k = int(config.get("references", 0)) if retrieval_k is None else retrieval_k
        # 재확인: 해당한다고 답한 주제를 하나씩 다시 물어 두 번 모두 해당일 때만 기록한다.
        # 기본은 끈다. 1.5B 모델 실측에서 오탐은 2건→0건이 되었으나 놓침이 2건→7건으로 늘었다.
        self.verify = bool(config.get("verify", False))
        self.last_counts: dict[str, int] = {}
        self.notes: list[str] = []
        self.stats = {"calls": 0, "seconds": 0.0, "discarded": 0, "rejected": 0}

    # ------------------------------------------------------------ 글 묶기와 선별
    @staticmethod
    def chunks(extracted: ExtractResult) -> list[Chunk]:
        out: list[Chunk] = []
        buf: list[str] = []
        first = part = ""
        size = 0

        def flush(last: str) -> None:
            nonlocal buf, size
            if buf:
                loc = first if first == last else f"{first} ~ {last}"
                out.append(Chunk("\n".join(buf), loc, part))
            buf, size = [], 0

        last = ""
        for seg in extracted.segments:
            if seg.part == PART_METADATA:
                continue
            if buf and (seg.part != part or size + len(seg.text) > CHUNK_CHARS):
                flush(last)
            if not buf:
                first, part = seg.location, seg.part
            text = seg.text
            while len(text) > CHUNK_CHARS:          # PDF 한 쪽처럼 긴 세그먼트는 잘라 넣는다
                buf.append(text[:CHUNK_CHARS])
                last = seg.location
                flush(last)
                first, part = seg.location, seg.part
                text = text[CHUNK_CHARS:]
            if text:
                buf.append(text)
                size += len(text)
            last = seg.location
        flush(last)
        return out

    def candidates(self, chunk: Chunk) -> list[Topic]:
        if self.mode == MODE_THOROUGH:
            return list(self.topics)
        return [t for t in self.topics if t.keywords.search(chunk.text)]

    # ------------------------------------------------------------ 질문 만들기
    def build_prompt(self, chunk: Chunk, topics: list[Topic]) -> str:
        lines = ["[주제]"]
        for no, t in enumerate(topics, 1):
            lines.append(f"{no}. {t.question}")
        refs = self._references(chunk, topics)
        if refs:
            lines.append("\n[참고 기준]")
            lines += [f"- {r}" for r in refs]
        lines += [
            "\n[글]", chunk.text,
            "\n위 글이 해당하는 주제의 번호를 고르세요. 주제마다 글에서 근거가 되는 구절을 "
            "글에 적힌 그대로 짧게 인용하고, 이유를 한 문장으로 쓰세요. "
            '해당하는 주제가 없으면 {"해당": []} 로 답하세요.',
        ]
        return "\n".join(lines)

    def _references(self, chunk: Chunk, topics: list[Topic]) -> list[str]:
        """기준팩에서 관련 조항을 찾아 짧게 덧붙인다(원문이 빌드된 경우)."""
        if not self.index or not self.retrieval_k:
            return []
        query = " ".join(t.question for t in topics)
        return [f"{c['label']} {c.get('title', '')}: {c['text'][:200]}"
                for c in self.index.search(query, self.retrieval_k)]

    # ------------------------------------------------------------ 답 검증
    def parse(self, raw: str, chunk: Chunk, topics: list[Topic]) -> list[tuple[Topic, str]]:
        """언어모델의 답에서 믿을 수 있는 항목만 골라 (주제, 이유)로 돌려준다."""
        try:
            data = json.loads(raw)
            items = data["해당"]
            assert isinstance(items, list)
        except Exception:
            self.stats["discarded"] += 1
            return []
        accepted, seen = [], set()
        body = _norm(chunk.text)
        for item in items:
            try:
                no, quote, reason = int(item["번호"]), str(item["인용"]), str(item["이유"])
            except Exception:
                self.stats["discarded"] += 1
                continue
            quote_n = _norm(quote)
            # 제시하지 않은 주제이거나, 글에 없는 구절을 근거로 댄 답은 버린다.
            if not 1 <= no <= len(topics) or len(quote_n) < 2 or quote_n not in body:
                self.stats["discarded"] += 1
                continue
            topic = topics[no - 1]
            if topic.id in seen:
                continue
            seen.add(topic.id)
            accepted.append((topic, reason))
        return accepted

    def confirm(self, chunk: Chunk, topic: Topic) -> bool:
        """한 주제만 놓고 다시 묻는다. 답을 읽지 못하면 해당으로 본다(놓치는 쪽보다 확인시키는 쪽)."""
        prompt = (f"[주제]\n{topic.question}\n\n[글]\n{chunk.text}\n\n"
                  "위 글에 이 주제에 해당하는 구체적인 내용이 실제로 적혀 있습니까? "
                  "주제와 관련된 낱말이 나오기만 하거나 제도를 일반적으로 설명하는 글이면 해당없음입니다.")
        raw = self._ask(prompt, VERIFY_SCHEMA, 20)
        try:
            return json.loads(raw)["판단"] != "해당없음"
        except Exception:
            return True

    def _ask(self, prompt: str, schema: dict, max_tokens: int = 300) -> str:
        raw = self.backend.generate(SYSTEM_PROMPT, prompt, schema, max_tokens)
        self.stats["calls"] += 1
        self.stats["seconds"] += getattr(self.backend, "last_stats", {}).get("seconds", 0.0)
        return raw

    def scrub(self, text: str) -> str:
        """이력에 남길 이유 문장에서 식별정보 꼴을 가린다."""
        for rule in self.scrub_rules:
            text = rule.pattern.sub(lambda m: MASKERS[rule.mask](m.group(0)), text)
        return text[:120]

    # ------------------------------------------------------------ 탐지
    def detect(self, extracted: ExtractResult) -> list[Finding]:
        self.last_counts, self.notes = {}, []
        todo = [(c, t) for c in self.chunks(extracted) if (t := self.candidates(c))]
        if len(todo) > self.max_chunks:
            self.notes.append(f"문맥 판단 대상 {len(todo)}개 구간 중 {self.max_chunks}개만 판단함")
            todo = todo[:self.max_chunks]
        findings: list[Finding] = []
        for chunk, topics in todo:
            raw = self._ask(self.build_prompt(chunk, topics), schema_for(len(topics)))
            for topic, reason in self.parse(raw, chunk, topics):
                if self.verify and not self.confirm(chunk, topic):
                    self.stats["rejected"] += 1
                    continue
                self.last_counts[topic.id] = self.last_counts.get(topic.id, 0) + 1
                findings.append(Finding(
                    rule_id=topic.id, category=topic.category, name=topic.name,
                    grade=self.grade, certainty=self.certainty, basis=topic.basis,
                    location=chunk.location, part=chunk.part,
                    masked=f"[언어모델 판단] {self.scrub(reason)}"))
        return findings
