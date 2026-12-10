"""프로그램 폴더 위치. 원본 실행과 설치 묶음(PyInstaller) 실행을 함께 지원한다."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """설치 묶음이면 실행 파일이 있는 폴더, 아니면 저장소 폴더."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def criteria_dir() -> Path:
    """기준팩 폴더. 실행 파일 옆의 criteria 폴더를 쓰므로 프로그램을 다시 설치하지 않고 교체할 수 있다."""
    env = os.environ.get("GONGGAE_CRITERIA")
    return Path(env) if env else app_root() / "criteria"
