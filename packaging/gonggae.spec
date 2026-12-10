# PyInstaller 설정. 직접 실행하지 말고 packaging/build.py 로 실행한다.
#  - 폴더형(onedir) 묶음: 실행 파일 2개(화면용, 명령줄용)가 라이브러리를 함께 쓴다.
#  - 기준팩·모델·라이선스는 여기 넣지 않고 build.py 가 실행 파일 옆에 따로 복사한다(교체하기 쉽게).
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs

ROOT = Path(SPECPATH).parent
WITH_LLM = os.environ.get("GONGGAE_WITH_LLM", "1") == "1"

UI = os.environ.get("GONGGAE_UI", "web")            # web: 브라우저 화면, qt: 데스크톱 화면(PySide6)

binaries, hiddenimports = [], ["app.web.server"] + (["app.ui.main_window"] if UI == "qt" else [])
if WITH_LLM:
    binaries += collect_dynamic_libs("llama_cpp")        # llama.cpp 실행 라이브러리
    hiddenimports += ["llama_cpp"]

a = Analysis(
    [str(ROOT / "packaging" / "launcher_gui.py"), str(ROOT / "packaging" / "launcher_cli.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=[(str(ROOT / "app" / "llm" / "evalset.yaml"), "app/llm"),
           (str(ROOT / "app" / "web" / "static"), "app/web/static")],
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "reportlab", "PyInstaller"] + ([] if WITH_LLM else ["llama_cpp"])
             + ([] if UI == "qt" else ["PySide6", "shiboken6"]),
    noarchive=False,
)
pyz = PYZ(a.pure)
scripts = {Path(s[1]).stem: s for s in a.scripts if Path(s[1]).stem.startswith("launcher_")}
common = [s for s in a.scripts if not Path(s[1]).stem.startswith("launcher_")]
gui = EXE(pyz, common + [scripts["launcher_gui"]], [], exclude_binaries=True,
          name="공개적합성검토기", console=False, upx=False)
cli = EXE(pyz, common + [scripts["launcher_cli"]], [], exclude_binaries=True,
          name="gonggae-cli", console=True, upx=False)
coll = COLLECT(gui, cli, a.binaries, a.datas, upx=False, name="공개적합성검토기")
