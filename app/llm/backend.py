"""로컬 언어모델 실행기. 모델은 PC 안의 파일(GGUF)에서 읽고, 네트워크를 쓰지 않는다."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Protocol


class LLMError(RuntimeError):
    pass


class Backend(Protocol):
    name: str

    def generate(self, system: str, user: str, schema: dict, max_tokens: int = 300) -> str:
        """JSON 문자열을 돌려준다."""
        ...


class LlamaCppBackend:
    """llama.cpp 로 GGUF 모델을 CPU에서 실행한다."""

    def __init__(self, model_path: str | Path, n_ctx: int = 4096, n_threads: int | None = None):
        self.model_path = Path(model_path)
        if not self.model_path.is_file():
            raise LLMError(f"모델 파일이 없음: {self.model_path}")
        try:
            from llama_cpp import Llama
        except ImportError as exc:
            raise LLMError("llama-cpp-python 이 설치되어 있지 않음") from exc
        self.name = self.model_path.stem
        started = time.perf_counter()
        try:
            self._llm = Llama(
                model_path=str(self.model_path), n_ctx=n_ctx,
                n_threads=n_threads or max(1, (os.cpu_count() or 2) - 1),
                n_gpu_layers=0, seed=0, verbose=False)
        except Exception as exc:
            raise LLMError(f"모델을 읽지 못함: {exc}") from exc
        self.load_seconds = time.perf_counter() - started
        self.last_stats: dict = {}

    def generate(self, system: str, user: str, schema: dict, max_tokens: int = 300) -> str:
        started = time.perf_counter()
        try:
            out = self._llm.create_chat_completion(
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={"type": "json_object", "schema": schema},
                temperature=0.0, seed=0, max_tokens=max_tokens)
        except Exception as exc:
            raise LLMError(f"언어모델 실행 오류: {exc}") from exc
        usage = out.get("usage") or {}
        self.last_stats = {"seconds": time.perf_counter() - started,
                           "prompt_tokens": usage.get("prompt_tokens", 0),
                           "completion_tokens": usage.get("completion_tokens", 0)}
        return out["choices"][0]["message"]["content"] or ""


_cache: dict[tuple, LlamaCppBackend] = {}


def get_backend(model_path: str | Path, n_threads: int | None = None) -> LlamaCppBackend:
    """모델 읽기는 오래 걸리므로 한 번 읽은 모델은 다시 쓴다."""
    key = (str(Path(model_path).resolve()), n_threads)
    if key not in _cache:
        _cache.clear()          # 메모리 절약: 한 번에 한 모델만 올려 둔다
        _cache[key] = LlamaCppBackend(model_path, n_threads=n_threads)
    return _cache[key]
