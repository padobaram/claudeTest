"""사용자 설정(PC별). 기준이 아니라 실행 환경에 관한 값만 둔다."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def config_dir() -> Path:
    env = os.environ.get("GONGGAE_HOME")
    return Path(env) if env else Path.home() / ".gonggae-checker"


@dataclass
class Settings:
    llm_enabled: bool = False
    model_path: str = ""
    llm_mode: str = "선별"       # 선별 | 정밀
    llm_threads: int = 0         # 0이면 자동(코어 수 - 1)
    llm_max_chunks: int = 40

    def resolved_model_path(self) -> str:
        """지정한 모델이 없으면 기본 모델(기본 위치에 있을 때)을 쓴다."""
        if self.model_path:
            return self.model_path
        from app.llm.models import default_model_path

        path = default_model_path()
        return str(path) if path.is_file() else ""

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or config_dir() / "settings.json"
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def save(self, path: Path | None = None) -> None:
        path = path or config_dir() / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
