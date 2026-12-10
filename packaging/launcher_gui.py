"""화면용 실행 파일의 시작점. 인자가 있으면 명령줄 기능으로 넘긴다."""
import os
import sys

# 창 전용 실행 파일(Windows)에는 출력 통로가 없다. 출력하다 멈추지 않도록 버리는 곳으로 돌린다.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))

import importlib.util  # noqa: E402

from app.cli import main  # noqa: E402

if __name__ == "__main__":
    # 브라우저 화면이 기본이다. 데스크톱 화면(PySide6)을 넣어 만든 묶음이면 그 화면을 연다.
    default = "gui" if importlib.util.find_spec("PySide6") else "web"
    sys.exit(main(sys.argv[1:] or [default]))
