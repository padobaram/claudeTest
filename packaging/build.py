"""설치 묶음 만들기.

    python packaging/build.py                 묶음 폴더 + 휴대형 압축파일
    python packaging/build.py --ui qt         브라우저 화면 대신 데스크톱 화면(PySide6)으로
    python packaging/build.py --no-llm        옵션 모드(언어모델 실행기) 없이
    python packaging/build.py --model 파일    모델 파일도 묶음에 넣기(1.1GB)
    python packaging/build.py --installer     Inno Setup 설치 파일까지(Windows, Inno Setup 필요)

묶음은 실행한 운영체제용으로만 만들어진다. Windows용은 Windows PC에서 실행해야 한다.
결과는 dist/ 아래에 생긴다.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
NAME = "공개적합성검토기"
BASE_PACKAGES = ["pypdf", "python-docx", "openpyxl", "python-pptx", "olefile", "PyYAML", "charset-normalizer"]
README_TXT = """공개적합성 검토기 {version}

[사내 내부용] 이 프로그램과 판별 결과는 기관 내부 업무용입니다.
프로그램, 기준팩, 언어모델 파일, 결과서를 기관 외부로 배포하거나 제공하지 마십시오.

실행
  {exe}            화면으로 실행(브라우저가 열립니다. 이 PC에서만 접속되며 인터넷을 쓰지 않습니다)
  gonggae-cli{ext} review 파일   명령줄로 검토

폴더 구성
  criteria\\    기준팩. 규정이 바뀌면 새 버전 폴더를 이 안에 넣으면 됩니다(가장 최신 버전을 씁니다).
  licenses\\    언어모델과 포함된 라이브러리의 라이선스
  models\\      (있는 경우) 옵션 모드용 언어모델 파일

옵션 모드(언어모델 추가 검토)
  {llm}

판별 이력과 설정은 사용자 폴더의 .gonggae-checker 에 저장됩니다. 프로그램을 지우거나 다시 설치해도 남습니다.
"""


def log(message: str) -> None:
    print(f"[build] {message}", flush=True)


def app_version() -> str:
    return re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")).group(1)


def check(with_llm: bool, ui: str = "web") -> None:
    missing = []
    for mod in ["PyInstaller", "pypdf", "docx", "openpyxl", "pptx", "olefile", "yaml"]:
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if ui == "qt":
        try:
            __import__("PySide6")
        except ImportError:
            missing.append("PySide6")
    if with_llm:
        try:
            __import__("llama_cpp")
        except ImportError:
            missing.append("llama_cpp (옵션 모드가 필요 없으면 --no-llm)")
    if missing:
        sys.exit("[build] 설치되지 않은 패키지: " + ", ".join(missing))


def latest_pack() -> Path:
    packs = sorted(p for p in (ROOT / "criteria").iterdir() if (p / "manifest.yaml").exists())
    if not packs:
        sys.exit("[build] 기준팩이 없음")
    return packs[-1]


def run_pyinstaller(with_llm: bool, work: Path, dist: Path, ui: str = "web") -> Path:
    env = dict(os.environ, GONGGAE_WITH_LLM="1" if with_llm else "0", GONGGAE_UI=ui)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--workpath", str(work), "--distpath", str(dist), str(ROOT / "packaging" / "gonggae.spec")]
    log("PyInstaller 실행 중(몇 분 걸릴 수 있음)")
    result = subprocess.run(cmd, env=env, cwd=ROOT)
    if result.returncode:
        sys.exit("[build] PyInstaller 실패")
    return dist / NAME


def copy_pack(out: Path) -> str:
    """기준팩을 실행 파일 옆에 복사한다. 기준 원문(sources)은 넣지 않고 빌드 결과만 넣는다."""
    pack = latest_pack()
    dest = out / "criteria" / pack.name
    shutil.copytree(pack, dest, ignore=shutil.ignore_patterns("sources", "__pycache__"))
    if not (dest / "build" / "clauses.jsonl").exists():
        log("주의: 기준 원문이 빌드되지 않은 기준팩입니다. 근거 조항 본문 없이 배포됩니다.")
        log("      먼저 python -m app criteria build --sources 관련법.zip 을 실행하세요.")
    return pack.name


def _requirements(names: list[str]) -> list[md.Distribution]:
    """포함되는 패키지와 그 의존 패키지를 모은다."""
    seen: dict[str, md.Distribution] = {}
    todo = list(names)
    while todo:
        name = re.split(r"[\s<>=!~;\[(]", todo.pop().strip(), maxsplit=1)[0]
        key = re.sub(r"[-_.]+", "-", name).lower()
        if not key or key in seen:
            continue
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue
        seen[key] = dist
        for req in dist.requires or []:
            if "extra ==" not in req:
                todo.append(req)
    return [seen[k] for k in sorted(seen)]


def copy_licenses(out: Path, with_llm: bool, ui: str = "web") -> int:
    """모델 라이선스와, 묶음에 들어가는 라이브러리의 라이선스 파일·목록을 넣는다."""
    dest = out / "licenses"
    shutil.copytree(ROOT / "licenses", dest)
    third = dest / "third_party"
    third.mkdir()
    rows = []
    for dist in _requirements(BASE_PACKAGES + (["PySide6-Essentials"] if ui == "qt" else [])
                              + (["llama-cpp-python"] if with_llm else [])):
        name, version = dist.metadata["Name"], dist.version
        meta = dist.metadata
        classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License")]
        license_text = meta.get("License-Expression") or "; ".join(classifiers) or (meta.get("License") or "").split("\n")[0][:80]
        copied = 0
        for f in dist.files or []:
            if re.search(r"(^|/)(LICEN[CS]E|COPYING|NOTICE)[^/]*$", str(f), re.I):
                src = Path(dist.locate_file(f))
                if src.is_file():
                    target = third / f"{name}-{version}"
                    target.mkdir(exist_ok=True)
                    shutil.copy2(src, target / src.name)
                    copied += 1
        rows.append(f"{name}\t{version}\t{license_text or '확인 필요'}\t{'사본 있음' if copied else '사본 없음(확인 필요)'}")
    (dest / "제3자_라이선스_목록.txt").write_text(
        "묶음에 포함된 라이브러리(패키지 메타데이터 기준, 자동 수집)\n"
        "배포 전에 각 라이선스의 조건을 확인하십시오. Python 자체의 라이선스(PSF)는 이 목록에 없습니다.\n\n"
        "이름\t버전\t라이선스\t라이선스 파일\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return len(rows)


def copy_model(out: Path, model: Path) -> None:
    from app.llm import models

    log(f"모델 파일 확인 중: {model}")
    models.verify(model)                     # 원본과 다르면 여기서 멈춘다
    dest = out / "models"
    dest.mkdir()
    shutil.copy2(model, dest / models.DEFAULT_MODEL["filename"])


def write_readme(out: Path, version: str, with_llm: bool, has_model: bool) -> None:
    ext = ".exe" if os.name == "nt" else ""
    if not with_llm:
        llm = "이 묶음에는 언어모델 실행기가 들어 있지 않습니다(기본 모드 전용)."
    elif has_model:
        llm = "모델 파일이 models 폴더에 들어 있습니다. 설정 탭에서 '기본 모델 적용'을 누르면 켜집니다."
    else:
        llm = ("모델 파일(qwen2.5-1.5b-instruct-q4_k_m.gguf, 1.1GB)을 이 폴더의 models 폴더나 "
               "사용자 폴더의 .gonggae-checker\\models 에 두고 설정 탭에서 '기본 모델 적용'을 누르세요.")
    (out / "읽어보세요.txt").write_text(
        README_TXT.format(version=version, exe=NAME + ext, ext=ext, llm=llm), encoding="utf-8")


def smoke_test(out: Path) -> None:
    """만든 실행 파일이 실제로 도는지 확인한다."""
    ext = ".exe" if os.name == "nt" else ""
    cli = out / f"gonggae-cli{ext}"
    sample = out.parent / "smoke.txt"
    sample.write_text("2026년 환경의 날 기념행사를 개최합니다.\n", encoding="utf-8")
    env = dict(os.environ, GONGGAE_HOME=str(out.parent / "smoke-home"))
    for args, expect in ([["criteria", "validate"], "검사 통과"],
                         [["review", str(sample), "--brief", "--no-save", "--no-llm"], "외부 공개 가능"]):
        r = subprocess.run([str(cli), *args], capture_output=True, env=env, timeout=300)
        text = r.stdout.decode("utf-8", "replace") + r.stdout.decode("cp949", "replace")
        if r.returncode or expect not in text:
            sys.exit(f"[build] 실행 확인 실패: {' '.join(args)}\n{text}\n{r.stderr.decode('utf-8', 'replace')}")
    sample.unlink()
    shutil.rmtree(out.parent / "smoke-home", ignore_errors=True)
    log("실행 확인 통과(기준팩 검사, 예시 파일 검토)")


def make_zip(out: Path, version: str) -> Path:
    base = out.parent / f"{NAME}-{version}-{sys.platform}"
    log("압축파일 만드는 중")
    archive = Path(shutil.make_archive(str(base), "zip", root_dir=out.parent, base_dir=out.name))
    digest = hashlib.sha256()
    with open(archive, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    Path(str(archive) + ".sha256").write_text(f"{digest.hexdigest()}  {archive.name}\n", encoding="utf-8")
    return archive


def make_installer(out: Path, version: str) -> None:
    if os.name != "nt":
        sys.exit("[build] 설치 파일은 Windows에서만 만들 수 있음")
    iscc = shutil.which("iscc") or next(
        (p for p in [Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
                     Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6" / "ISCC.exe"] if p.is_file()), None)
    if not iscc:
        sys.exit("[build] Inno Setup(ISCC.exe)을 찾을 수 없음. 설치한 뒤 다시 실행하세요.")
    r = subprocess.run([str(iscc), f"/DAppVersion={version}", f"/DSourceDir={out}",
                        f"/DOutputDir={out.parent}", str(ROOT / "packaging" / "installer.iss")])
    if r.returncode:
        sys.exit("[build] 설치 파일 만들기 실패")


def main() -> int:
    parser = argparse.ArgumentParser(description="설치 묶음 만들기")
    parser.add_argument("--no-llm", action="store_true", help="언어모델 실행기를 넣지 않음(기본 모드 전용)")
    parser.add_argument("--model", help="묶음에 넣을 기본 모델 파일(.gguf)")
    parser.add_argument("--installer", action="store_true", help="Inno Setup 설치 파일도 만듦(Windows)")
    parser.add_argument("--ui", choices=["web", "qt"], default="web",
                        help="web: 브라우저 화면(기본), qt: 데스크톱 화면(PySide6 포함)")
    parser.add_argument("--no-zip", action="store_true")
    parser.add_argument("--dist", default=str(ROOT / "dist"))
    args = parser.parse_args()
    with_llm = not args.no_llm
    if args.model and not with_llm:
        sys.exit("[build] --model 과 --no-llm 은 함께 쓸 수 없음")

    check(with_llm, args.ui)
    version = app_version()
    dist = Path(args.dist)
    out = run_pyinstaller(with_llm, dist / "_work", dist, args.ui)
    pack = copy_pack(out)
    count = copy_licenses(out, with_llm, args.ui)
    if args.model:
        copy_model(out, Path(args.model))
    write_readme(out, version, with_llm, bool(args.model))
    smoke_test(out)
    log(f"묶음 폴더: {out}")
    log(f"  프로그램 {version}, 기준팩 {pack}, 옵션 모드 {'포함' if with_llm else '미포함'}, "
        f"모델 {'포함' if args.model else '미포함'}, 라이브러리 라이선스 {count}건")
    if not args.no_zip:
        log(f"휴대형 압축파일: {make_zip(out, version)}")
    if args.installer:
        make_installer(out, version)
    shutil.rmtree(dist / "_work", ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
