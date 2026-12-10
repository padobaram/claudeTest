"""기본 언어모델 정보와 내려받기·무결성 확인.

모델 파일은 저장소와 설치본에 넣지 않는다(1.1GB). 인터넷망 PC에서는 `python -m app llm setup` 으로
내려받고, 업무망 PC에서는 승인된 경로로 반입한 파일을 기본 위치에 복사한다.
검토(1차)는 네트워크를 쓰지 않는다. 내려받기는 사용자가 이 명령을 직접 실행할 때만 일어난다.
"""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from app.llm.backend import LLMError
from app.paths import app_root, is_frozen
from app.settings import config_dir

DEFAULT_MODEL = {
    "name": "Qwen2.5-1.5B-Instruct (q4_k_m)",
    "filename": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
    "url": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
    "source": "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF",
    "sha256": "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
    "size": 1117320736,
    "license": "Apache License 2.0",
    "copyright": "Copyright 2024 Alibaba Cloud",
}


def default_model_path() -> Path:
    """기본 모델의 위치. 프로그램 폴더의 models 에 들어 있으면 그것을, 아니면 사용자 폴더를 쓴다."""
    bundled = app_root() / "models" / DEFAULT_MODEL["filename"]
    if is_frozen() and bundled.is_file():
        return bundled
    return config_dir() / "models" / DEFAULT_MODEL["filename"]


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify(path: Path, expected: str | None = None) -> None:
    """파일이 배포처의 원본과 같은지 확인한다. 다르면 LLMError."""
    path = Path(path)
    if not path.is_file():
        raise LLMError(f"모델 파일이 없음: {path}")
    actual = sha256_of(path)
    if actual != (expected or DEFAULT_MODEL["sha256"]):
        raise LLMError(f"모델 파일이 원본과 다름(SHA-256 불일치): {path}")


def fetch(dest: Path | None = None, url: str | None = None, progress=None) -> Path:
    """기본 모델을 내려받아 무결성을 확인한다. 확인에 실패한 파일은 남기지 않는다."""
    dest = Path(dest or default_model_path())
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        with urllib.request.urlopen(url or DEFAULT_MODEL["url"], timeout=60) as res, open(part, "wb") as out:
            total, done = int(res.headers.get("Content-Length") or 0), 0
            while block := res.read(1 << 20):
                out.write(block)
                done += len(block)
                if progress:
                    progress(done, total)
        verify(part)
    except LLMError:
        part.unlink(missing_ok=True)
        raise
    except Exception as exc:
        part.unlink(missing_ok=True)
        raise LLMError(f"모델을 내려받지 못함: {exc}") from exc
    part.replace(dest)
    return dest
