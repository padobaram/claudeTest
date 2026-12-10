"""설치 묶음 관련 시험(묶기 자체는 시간이 걸려 여기서 돌리지 않는다)."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]


def _build_module():
    spec = importlib.util.spec_from_file_location("gonggae_build", ROOT / "packaging" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_paths_follow_executable_when_frozen(tmp_path, monkeypatch):
    from app import paths

    assert paths.app_root() == ROOT and paths.criteria_dir() == ROOT / "criteria"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "검토기.exe"))
    assert paths.app_root() == tmp_path and paths.criteria_dir() == tmp_path / "criteria"
    monkeypatch.setenv("GONGGAE_CRITERIA", str(tmp_path / "다른곳"))
    assert paths.criteria_dir() == tmp_path / "다른곳"


def test_bundled_model_is_preferred_when_frozen(tmp_path, monkeypatch):
    from app.llm import models

    user = models.default_model_path()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "검토기.exe"))
    assert models.default_model_path() == user                      # 묶음에 모델이 없으면 사용자 폴더
    bundled = tmp_path / "models" / models.DEFAULT_MODEL["filename"]
    bundled.parent.mkdir()
    bundled.write_bytes(b"GGUF")
    assert models.default_model_path() == bundled


def test_pack_copy_excludes_sources(tmp_path):
    build = _build_module()
    name = build.copy_pack(tmp_path)
    dest = tmp_path / "criteria" / name
    assert (dest / "manifest.yaml").exists() and (dest / "rules").is_dir()
    assert not (dest / "sources").exists()


def test_license_collection_and_readme(tmp_path):
    build = _build_module()
    count = build.copy_licenses(tmp_path, with_llm=False)
    listing = (tmp_path / "licenses" / "제3자_라이선스_목록.txt").read_text(encoding="utf-8")
    assert count >= 8 and "PyYAML" in listing and "llama" not in listing.lower()
    assert (tmp_path / "licenses" / "Qwen2.5-1.5B-Instruct-LICENSE.txt").exists()
    build.write_readme(tmp_path, "0.1.0", with_llm=True, has_model=False)
    text = (tmp_path / "읽어보세요.txt").read_text(encoding="utf-8")
    assert "[사내 내부용]" in text and "기본 모델 적용" in text


def test_packaging_files_exist_and_version_is_read():
    build = _build_module()
    assert build.app_version().count(".") == 2
    for name in ("gonggae.spec", "installer.iss", "build_windows.bat", "launcher_gui.py", "launcher_cli.py"):
        assert (ROOT / "packaging" / name).is_file()
