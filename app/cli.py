"""명령줄 실행기.

  python -m app web                       브라우저 화면 실행(이 PC에서만 접속)
  python -m app gui                       데스크톱 화면 실행
  python -m app review 파일...            파일 검토
  python -m app history [--verify]        판별 이력 조회·무결성 확인
  python -m app llm setup                 기본 언어모델 적용(없으면 내려받기)
  python -m app llm bench [--model 파일]  언어모델 속도·정확도 측정
  python -m app criteria build --sources  기준팩 빌드
  python -m app criteria validate         기준팩 검사
  python -m app criteria list             기준 문서 목록
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from app.audit.store import AuditStore
from app.criteria import builder
from app.criteria.pack import CriteriaPack
from app.llm.backend import LLMError
from app.llm.factory import build_context_detector
from app.pipeline import review_file
from app.paths import criteria_dir
from app.report import render
from app.simple import render_lines
from app.settings import Settings



def default_db() -> Path:
    env = os.environ.get("GONGGAE_DB")
    return Path(env) if env else Path.home() / ".gonggae-checker" / "history.db"


def load_pack(arg: str | None) -> CriteriaPack:
    return CriteriaPack(Path(arg)) if arg else CriteriaPack.latest(criteria_dir())


def _expand(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for p in map(Path, paths):
        files += sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else [p]
    return files


def cmd_review(args) -> int:
    pack = load_pack(args.pack)
    errors = pack.validate()
    if errors:
        print("기준팩에 문제가 있어 검토를 시작하지 않습니다:", *errors, sep="\n  - ", file=sys.stderr)
        return 2
    store = None if args.no_save else AuditStore(args.db or default_db())
    try:
        context = _context(pack, args)
    except LLMError as exc:
        print(f"언어모델을 쓸 수 없습니다: {exc}", file=sys.stderr)
        return 2
    reviews = []
    for path in _expand(args.files):
        if not path.exists():
            print(f"파일 없음: {path}", file=sys.stderr)
            continue
        review = review_file(path, pack, store, context)
        reviews.append(review)
        if args.brief:
            print(review["file"]["name"], *render_lines(review), "", sep="\n")
        elif not args.json:
            print(render(review, pack, args.max_findings))
    if args.json:
        print(json.dumps(reviews, ensure_ascii=False, indent=2))
    return 0 if reviews else 1


def _context(pack: CriteriaPack, args):
    """명령줄 옵션이 있으면 그것을, 없으면 저장된 설정을 따른다."""
    settings = Settings.load()
    if getattr(args, "model", None):
        settings.llm_enabled, settings.model_path = True, args.model
    if getattr(args, "no_llm", False):
        settings.llm_enabled = False
    if getattr(args, "thorough", False):
        settings.llm_mode = "정밀"
    return build_context_detector(pack, settings)


def cmd_llm(args) -> int:
    from app.llm import bench
    from app.llm.backend import get_backend

    from app.llm import models
    from app.notice import INTERNAL_NOTICE, MODEL_NOTICE
    from app.settings import Settings

    if args.action == "setup":
        path = Path(args.model) if args.model else models.default_model_path()
        try:
            if path.is_file():
                print(f"모델 파일 확인 중: {path}")
                models.verify(path)
            else:
                print(f"기본 모델을 내려받습니다({models.DEFAULT_MODEL['size'] / 1e9:.1f}GB): {models.DEFAULT_MODEL['url']}")
                models.fetch(path)
        except LLMError as exc:
            print(f"기본 모델을 적용하지 못했습니다: {exc}", file=sys.stderr)
            return 2
        settings = Settings.load()
        settings.llm_enabled = True
        settings.model_path = "" if path == models.default_model_path() else str(path)
        settings.save()
        print(f"기본 모델을 적용했습니다: {models.DEFAULT_MODEL['name']}\n  위치: {path}\n  무결성(SHA-256): 일치")
        print(MODEL_NOTICE, INTERNAL_NOTICE, sep="\n")
        return 0
    pack = load_pack(args.pack)
    model = args.model or Settings.load().resolved_model_path()
    if not model:
        print("언어모델 파일이 없습니다. --model 로 지정하거나 `python -m app llm setup` 을 먼저 실행하세요.", file=sys.stderr)
        return 2
    try:
        backend = get_backend(model, args.threads or None)
        result = bench.run(pack, backend, "정밀" if args.thorough else "선별")
    except LLMError as exc:
        print(f"언어모델을 쓸 수 없습니다: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else bench.render(result))
    return 0


def cmd_history(args) -> int:
    store = AuditStore(args.db or default_db())
    if args.verify:
        problems = store.verify()
        print("이력 무결성: 이상 없음" if not problems else "이력 무결성 문제:\n  - " + "\n  - ".join(problems))
        return 1 if problems else 0
    rows = store.search(name=args.name, since=args.since, until=args.until, limit=args.limit)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for r in rows:
        verdicts = ", ".join(f"{v['name']}={v['verdict']}" for v in r["verdicts"])
        print(f"{r['reviewed_at']}  {r['file']['name']}  [{r['grade_name']}]  기준팩 {r['criteria_version']}")
        print(f"    {verdicts}")
    print(f"{len(rows)}건")
    return 0


def cmd_criteria(args) -> int:
    pack = load_pack(args.pack)
    if args.action == "build":
        if not args.sources:
            print("--sources 로 기준 원문 폴더 또는 압축파일을 지정하세요.", file=sys.stderr)
            return 2
        lock = builder.build(pack.root, Path(args.sources))
        for doc_id, info in lock["documents"].items():
            print(f"  {doc_id}: 조문·단락 {info['clauses']}개, {info['chars']:,}자")
        for problem in lock["problems"]:
            print(f"  문제: {problem}")
        pack = CriteriaPack(pack.root)
    if args.action == "list":
        for d in pack.documents.values():
            date = d.effective_date.isoformat() if d.effective_date else "-"
            print(f"  {d.id:20} {d.status:5} {d.usage:5} 시행 {date:10} {d.title}")
        return 0
    errors = pack.validate()
    state = "원문 빌드됨" if pack.built else "원문 미빌드(조항 존재 여부는 검사하지 못함)"
    print(f"기준팩 {pack.version}: 문서 {len(pack.documents)}개, 규칙 {len(pack.rules)}개, {state}")
    if errors:
        print("문제:", *errors, sep="\n  - ")
        return 1
    print("검사 통과")
    return 0


def cmd_gui(args) -> int:
    from app.ui.main_window import run

    return run(Path(args.pack) if args.pack else None, Path(args.db) if args.db else None)


def cmd_web(args) -> int:
    from app.web import server

    pack = load_pack(args.pack)
    errors = pack.validate()
    if errors:
        print("기준팩에 문제가 있어 시작하지 않습니다:", *errors, sep="\n  - ", file=sys.stderr)
        return 2
    return server.run(pack, Path(args.db) if args.db else default_db(), port=args.port,
                      open_browser=not args.no_browser,
                      auto_exit=not (args.no_auto_exit or args.no_browser))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app", description="문서 외부 공개·활용 적합성 판별")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("review", help="파일 검토")
    p.add_argument("files", nargs="+")
    p.add_argument("--pack"), p.add_argument("--db")
    p.add_argument("--no-save", action="store_true", help="이력에 남기지 않음")
    p.add_argument("--json", action="store_true")
    p.add_argument("--max-findings", type=int, default=30)
    p.add_argument("--model", help="문맥 판단에 쓸 언어모델 파일(GGUF)")
    p.add_argument("--thorough", action="store_true", help="모든 구간을 언어모델로 판단(느림)")
    p.add_argument("--no-llm", action="store_true", help="설정과 무관하게 규칙만 사용")
    p.add_argument("--brief", action="store_true", help="한눈에 보기(결론·이유·할 일)만 출력")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("history", help="판별 이력")
    p.add_argument("--db"), p.add_argument("--name"), p.add_argument("--since"), p.add_argument("--until")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--verify", action="store_true", help="해시 체인 검증")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("criteria", help="기준팩 관리")
    p.add_argument("action", choices=["build", "validate", "list"])
    p.add_argument("--pack"), p.add_argument("--sources")
    p.set_defaults(func=cmd_criteria)

    p = sub.add_parser("llm", help="언어모델 속도·정확도 측정")
    p.add_argument("action", choices=["bench", "setup"])
    p.add_argument("--model"), p.add_argument("--pack")
    p.add_argument("--threads", type=int, default=0)
    p.add_argument("--thorough", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_llm)

    p = sub.add_parser("web", help="브라우저 화면 실행(이 PC에서만 접속)")
    p.add_argument("--pack"), p.add_argument("--db")
    p.add_argument("--port", type=int, default=0, help="포트 번호(기본: 빈 포트 자동 선택)")
    p.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")
    p.add_argument("--no-auto-exit", action="store_true", help="브라우저가 닫혀도 끝내지 않음")
    p.set_defaults(func=cmd_web)

    p = sub.add_parser("gui", help="화면 실행")
    p.add_argument("--pack"), p.add_argument("--db")
    p.set_defaults(func=cmd_gui)

    args = parser.parse_args(argv)
    return args.func(args)
