"""탐지기 플러그인 공통 인터페이스.

규칙 탐지기, (향후) LLM 문맥 판단기가 모두 이 형태를 따른다.
"""
from __future__ import annotations

from typing import Protocol

from app.models import ExtractResult, Finding


class Detector(Protocol):
    name: str

    def detect(self, extracted: ExtractResult) -> list[Finding]:
        ...
