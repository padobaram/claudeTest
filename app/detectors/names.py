"""사람 이름 탐지기.

언어모델 없이 '성씨로 시작하는 2~4글자 한글 낱말'을 후보로 보고,
이름임을 뒷받침하는 문맥(이름표, 직위, 표의 열 제목, 다른 식별정보와의 동반)이 있을 때만 탐지한다.
설정은 기준팩의 names.yaml 에 있다.
"""
from __future__ import annotations

import re

from app.detectors.validators import _valid_birth
from app.models import PART_METADATA, ExtractResult, Finding, Segment

_HANGUL_TOKEN = re.compile(r"(?<![가-힣])[가-힣]{2,5}(?![가-힣])")
_PARTICLES = "은는이가을를의에께와과도"
_IDENTIFIER = re.compile(
    r"(?<!\d)\d{6}\s?[-–]\s?[1-8]\d{6}(?!\d)"            # 주민등록번호 꼴
    r"|(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"   # 휴대전화
    r"|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")    # 전자우편
_ROW_SUFFIX = re.compile(r"\s*\d+행$")
MAX_FINDINGS = 500


def mask_name(name: str) -> str:
    if len(name) <= 2:
        return name[0] + "*"
    return name[0] + "*" * (len(name) - 2) + name[-1]


def _words(value) -> set[str]:
    return set(value.split()) if isinstance(value, str) else set(value or [])


class NameDetector:
    name = "names"

    def __init__(self, config: dict):
        self.rule_id = config.get("id", "PI-NAME")
        self.category = config.get("category", "B")
        self.label = config.get("name", "사람 이름(성명)")
        self.grade = config.get("grade", "S")
        self.certainty = config.get("certainty", "확인필요")
        self.basis = list(config.get("basis") or [])
        self.surnames = _words(config.get("surnames"))
        self.double_surnames = _words(config.get("double_surnames"))
        self.labels = _words(config.get("labels"))
        self.column_labels = _words(config.get("column_labels"))
        self.titles = _words(config.get("titles"))
        self.given = _words(config.get("given_syllables"))
        self.stopwords = _words(config.get("stopwords")) | self.labels | self.column_labels | self.titles
        alt = lambda words: "|".join(sorted(map(re.escape, words), key=len, reverse=True))  # noqa: E731
        name = r"([가-힣]{2,5})(?![가-힣])"
        spaced = "|".join(r"\s*".join(map(re.escape, w)) for w in ("성명", "이름", "성함"))
        label = rf"(?<![가-힣])(?:{alt(self.labels)}|{spaced})" if self.labels else None
        # 강한 근거: 성명: 홍길동 / 신청인(홍길동)
        self._label_sep_re = re.compile(rf"{label}\s*[:：(\[]\s*{name}") if label else None
        # 약한 근거: 담당자 홍길동 / 성 명  홍길동
        self._label_re = re.compile(rf"{label}\s+{name}") if label else None
        particles = r"(?:께서|에게|으로|은|는|이|가|을|를|의|에|께|와|과|도|로)?(?![가-힣])"
        attached = self.titles & {"씨", "님"}
        spaced_titles = self.titles - attached
        # 홍길동 과장 / 홍길동씨 / 과장 홍길동
        self._title_after_re = re.compile(
            rf"(?<![가-힣])([가-힣]{{2,4}})(?:\s+(?:{alt(spaced_titles)})|\s?(?:{alt(attached)}))"
            + particles) if spaced_titles and attached else None
        self._title_before_re = re.compile(
            rf"(?<![가-힣])(?:{alt(spaced_titles - {'군', '양'})})\s+{name}") if spaced_titles else None
        # 직무상 공개되는 이름: 홍길동 의원 / 장관 홍길동
        public = config.get("public") or {}
        self.public = public
        roles = _words(public.get("roles"))
        self.stopwords |= roles
        self._public_re = re.compile(
            rf"(?<![가-힣])(?:([가-힣]{{2,4}})\s?(?:{alt(roles)})" + particles
            + rf"|(?:{alt(roles)})\s+{name})") if roles else None
        self.last_counts: dict[str, int] = {}

    def public_names(self, text: str) -> set[str]:
        """이 글에서 공직 호칭과 함께 나온 이름. 식별정보가 함께 있는 줄은 제외한다."""
        found: set[str] = set()
        if self._public_re is None:
            return found
        for line in text.splitlines():
            if self._has_identifier(line):
                continue
            for m in self._public_re.finditer(line):
                if n := self.as_name(m.group(1) or m.group(2), strict=True):
                    found.add(n)
        return found

    # ------------------------------------------------------------ 이름 꼴 판정
    def as_name(self, token: str, strict: bool = False) -> str | None:
        """이름으로 볼 수 있으면 (조사를 뗀) 이름을, 아니면 None을 돌려준다.

        strict=True 는 문장 속 후보에 쓴다: 세 글자 이상이고, 성 뒤 글자가 모두 이름에 흔한 글자여야 한다.
        """
        token = token.strip()
        stem = token[:-1] if token[-1:] in _PARTICLES else None
        if stem and stem in self.stopwords:          # '사람은', '경우에' 같은 낱말+조사
            return None
        for candidate in (token, stem):
            if not candidate or not self._shape_ok(candidate) or candidate in self.stopwords:
                continue
            if strict:
                given = candidate[2:] if candidate[:2] in self.double_surnames else candidate[1:]
                if len(candidate) < 3 or not all(ch in self.given for ch in given):
                    continue
            return candidate
        return None

    def _shape_ok(self, token: str) -> bool:
        if not re.fullmatch(r"[가-힣]{2,4}", token):
            return False
        if token[:2] in self.double_surnames:
            return 3 <= len(token) <= 4
        return token[0] in self.surnames and len(token) <= 3

    # ------------------------------------------------------------ 탐지
    def detect(self, extracted: ExtractResult) -> list[Finding]:
        hits: list[tuple[str, Segment, bool]] = []    # (이름, 세그먼트, 직무상 공개 여부)
        columns: dict[str, set[int]] = {}             # 줄 단위 표: 표 → 성명 열 번호
        cell_columns: dict[int, dict[int, int]] = {}  # 칸 단위 표: 표 → {성명 열: 제목 행}
        prev: Segment | None = None
        for seg in extracted.segments:
            if seg.part == PART_METADATA:
                continue
            names: list[str] = []
            if seg.cells is not None:
                names += self._from_row(seg, columns)
            if seg.cell is not None:
                names += self._from_cell(seg, cell_columns)
            # 이름표 칸 바로 다음 칸·문단(성명 | 홍길동)
            if prev is not None and self._is_label(prev.text) and (n := self.as_name(seg.text)):
                names.append(n)
            names += self._from_text(seg.text)
            public = self.public_names(seg.text)
            names += sorted(public)
            for n in dict.fromkeys(names):
                hits.append((n, seg, n in public))
            prev = seg

        findings, seen = [], set()
        counts: dict[str, int] = {}
        public_id = self.public.get("id", "PUB-NAME")
        for name, seg, is_public in hits:
            masked = mask_name(name)
            key = (seg.location, name)
            if key in seen:
                continue
            seen.add(key)
            rule_id = public_id if is_public else self.rule_id
            counts[rule_id] = counts.get(rule_id, 0) + 1
            if counts[rule_id] > MAX_FINDINGS:
                continue
            if is_public:      # 등급 없음(참고): 등급 추정과 판정에 영향을 주지 않는다
                findings.append(Finding(
                    rule_id=public_id, category=self.category,
                    name=self.public.get("name", "직무상 공개되는 이름(공개 가능)"), grade=None,
                    certainty="확정", basis=list(self.public.get("basis") or []),
                    location=seg.location, part=seg.part, masked=masked))
                continue
            findings.append(Finding(
                rule_id=self.rule_id, category=self.category, name=self.label, grade=self.grade,
                certainty=self.certainty, basis=self.basis, location=seg.location,
                part=seg.part, masked=masked))
        self.last_counts = counts
        return findings

    def _is_label(self, text: str) -> bool:
        return re.sub(r"[\s:：()]", "", text) in (self.labels | self.column_labels)

    def _from_row(self, seg: Segment, columns: dict[str, set[int]]) -> list[str]:
        table = _ROW_SUFFIX.sub("", seg.location)
        cells = seg.cells or []
        header = {i for i, c in enumerate(cells) if re.sub(r"\s", "", c) in self.column_labels}
        names = []
        # 같은 줄에서 이름표 칸 바로 오른쪽 칸(가로형 서식)
        for i in header:
            if i + 1 < len(cells) and (n := self.as_name(cells[i + 1])):
                names.append(n)
        if header:
            # 오른쪽 칸에 이름이 있으면 가로형 서식(성명 | 홍길동)이므로 열 제목으로 삼지 않는다.
            if not names:
                columns[table] = header
            return names
        for i in columns.get(table, ()):
            if i < len(cells) and (n := self.as_name(cells[i])):
                names.append(n)
        return names

    def _from_cell(self, seg: Segment, cell_columns: dict[int, dict[int, int]]) -> list[str]:
        table, row, col = seg.cell
        if re.sub(r"\s", "", seg.text) in self.column_labels:
            cell_columns.setdefault(table, {}).setdefault(col, row)
            return []
        header_row = cell_columns.get(table, {}).get(col)
        if header_row is not None and row > header_row and (n := self.as_name(seg.text)):
            return [n]
        return []

    def _from_text(self, text: str) -> list[str]:
        names: list[str] = []
        for line in text.splitlines():
            if self._label_sep_re is not None:
                names += [n for m in self._label_sep_re.finditer(line) if (n := self.as_name(m.group(1)))]
            for regex in (self._label_re, self._title_before_re, self._title_after_re):
                if regex is not None:
                    names += [n for m in regex.finditer(line)
                              if (n := self.as_name(m.group(1), strict=True))]
            # 같은 줄에 다른 식별정보가 있으면 이름 꼴 낱말도 이름으로 본다.
            if self._has_identifier(line):
                names += [n for m in _HANGUL_TOKEN.finditer(line)
                          if (n := self.as_name(m.group(0), strict=True))]
        return names

    @staticmethod
    def _has_identifier(line: str) -> bool:
        for m in _IDENTIFIER.finditer(line):
            raw = m.group(0)
            if "@" in raw or raw.startswith("01"):
                return True
            d = re.sub(r"\D", "", raw)
            if len(d) == 13 and _valid_birth(d[0:2], d[2:4], d[4:6], d[6]):
                return True
        return False
