"""파이프라인 단계 사이에서 주고받는 자료 구조."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

# 세그먼트가 문서의 어느 부분에서 나왔는지
PART_BODY = "body"
PART_HEADER = "header"      # 머리말·꼬리말
PART_COMMENT = "comment"    # 메모·슬라이드 노트
PART_HIDDEN = "hidden"      # 숨김 시트·슬라이드, 변경내용 추적의 삭제분
PART_METADATA = "metadata"  # 문서 속성

STATUS_OK = "ok"
STATUS_PARTIAL = "partial"  # 일부만 추출됨(스캔본 의심, 압축 내 일부 실패 등)
STATUS_FAILED = "failed"    # 추출 불가(암호, DRM, 미지원, 손상)


@dataclass
class Segment:
    text: str
    location: str
    part: str = PART_BODY
    cells: list[str] | None = None       # 표의 한 줄일 때: 칸 위치를 유지한 값 목록
    cell: tuple[int, int, int] | None = None   # 표 안의 문단일 때: (표 번호, 행, 열)


@dataclass
class ExtractResult:
    name: str
    format: str
    status: str = STATUS_OK
    segments: list[Segment] = field(default_factory=list)
    metadata: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    reason: str = ""                      # 실패·부분 추출 사유
    children: list["ExtractResult"] = field(default_factory=list)  # 압축파일 내부

    def char_count(self) -> int:
        return sum(len(s.text) for s in self.segments)


@dataclass
class Finding:
    rule_id: str
    category: str
    name: str
    grade: str | None          # "C" | "S" | None(참고)
    certainty: str             # "확정" | "확인필요"
    basis: list[dict]          # [{"ref": "문서ID#조", "detail": "제2항제9호"}]
    location: str
    part: str
    masked: str                # 마스킹된 탐지 문자열. 원문은 저장하지 않는다.
    member: str = ""           # 압축파일 내부 파일명

    def to_dict(self) -> dict:
        return asdict(self)
