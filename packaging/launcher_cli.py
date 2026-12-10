"""명령줄용 실행 파일의 시작점(검은 창에 결과를 출력)."""
import sys

from app.cli import main

if __name__ == "__main__":
    sys.exit(main())
