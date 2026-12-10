"""설정과 기준팩으로 문맥 판단기를 만든다."""
from __future__ import annotations

from app.criteria.pack import CriteriaPack
from app.criteria.search import ClauseIndex
from app.detectors.context import ContextDetector
from app.llm.backend import LLMError, get_backend
from app.settings import Settings


def build_context_detector(pack: CriteriaPack, settings: Settings, backend=None) -> ContextDetector | None:
    """문맥 판단을 쓰지 않는 설정이면 None. 모델을 읽지 못하면 LLMError."""
    if backend is None:
        if not settings.llm_enabled:
            return None
        model_path = settings.resolved_model_path()
        if not model_path:
            raise LLMError("언어모델 파일이 지정되지 않음(기본 모델도 기본 위치에 없음)")
        backend = get_backend(model_path, settings.llm_threads or None)
    if not pack.context:
        raise LLMError("기준팩에 문맥 판단 주제(context.yaml)가 없음")
    index = ClauseIndex.from_pack(pack) if pack.built else None
    return ContextDetector(
        pack.context, backend, index=index, clauses=pack.clauses, mode=settings.llm_mode,
        max_chunks=settings.llm_max_chunks,
        scrub_rules=[r for r in pack.rules if r.grade and r.mask != "none"])
