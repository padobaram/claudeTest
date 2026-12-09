"""명령줄 실행기.

  python -m app gui                       화면 실행
  python -m app review 파일...            파일 검토
  python -m app history [--verify]        판별 이력 조회·무결성 확인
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
from app.pipeline import review_file
from app.report import render

ROOT = Path(__file__).resolve().parent.parent


def default_db() -> Path:
    env = os.environ.get("GONGGAE_DB")
    return Path(env) if env else Path.home() / ".gonggae-checker" / "history.db"


def load_pack(arg: str | None) -> CriteriaPack:
    return CriteriaPack(Path(arg)) if arg else CriteriaPack.latest(ROOT / "criteria")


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
    reviews = []
    for path in _expand(args.files):
        if not path.exists():
            print(f"파일 없음: {path}", file=sys.stderr)
            continue
        review = review_file(path, pack, store)
        reviews.append(review)
        if not args.json:
            print(render(review, pack, args.max_findings))
    if args.json:
        print(json.dumps(reviews, ensure_ascii=False, indent=2))
    return 0 if reviews else 1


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app", description="문서 외부 공개·활용 적합성 판별")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("review", help="파일 검토")
    p.add_argument("files", nargs="+")
    p.add_argument("--pack"), p.add_argument("--db")
    p.add_argument("--no-save", action="store_true", help="이력에 남기지 않음")
    p.add_argument("--json", action="store_true")
    p.add_argument("--max-findings", type=int, default=30)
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

    p = sub.add_parser("gui", help="화면 실행")
    p.add_argument("--pack"), p.add_argument("--db")
    p.set_defaults(func=cmd_gui)

    args = parser.parse_args(argv)
    return args.func(args)
