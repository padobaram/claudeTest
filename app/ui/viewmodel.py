"""검토 결과를 화면 표에 넣을 행으로 바꾼다. Qt에 의존하지 않아 따로 시험할 수 있다."""
from __future__ import annotations

from app.criteria.pack import CriteriaPack

VERDICT_COLORS = {"가능": "#1b7f3b", "조건부": "#b26a00", "불가": "#c62828", "판정불가": "#616161"}
GRADE_COLORS = {"O": "#1b7f3b", "S?": "#b26a00", "S": "#c62828", "C": "#7b1fa2", None: "#616161"}
PART_NAMES = {"body": "본문", "header": "머리말·꼬리말", "comment": "메모·노트",
              "hidden": "숨김 요소", "metadata": "문서 속성"}
FINDING_HEADERS = ["분류", "탐지 항목", "등급", "확실성", "탐지 내용(마스킹)", "위치", "근거"]
VERDICT_HEADERS = ["활용 목적", "판정", "조건·사유", "근거"]
HISTORY_HEADERS = ["판별 일시", "파일명", "추정 등급", "외부 공개", "상용 AI", "내부 AI 학습", "외부 제공", "기준팩"]
DOCUMENT_HEADERS = ["문서", "발령기관", "종류", "상태", "시행일", "용도", "조문·단락", "비고"]


def basis_text(pack: CriteriaPack, basis: list[dict]) -> str:
    return "\n".join(pack.describe_ref(b) for b in basis)


def verdict_rows(review: dict, pack: CriteriaPack) -> list[list[str]]:
    return [[v["name"], v["verdict"], v["condition"], basis_text(pack, v["basis"])]
            for v in review["verdicts"]]


def finding_rows(review: dict, pack: CriteriaPack) -> list[list[str]]:
    rows = []
    for f in review["findings"]:
        where = f["location"]
        if f.get("member"):
            where = f"{f['member']} > {where}"
        part = PART_NAMES.get(f["part"], f["part"])
        if f["part"] != "body":
            where = f"{where} [{part}]"
        rows.append([f["category"], f["name"], f["grade"] or "참고", f["certainty"],
                     f["masked"], where, basis_text(pack, f["basis"])])
    return rows


def summary_lines(review: dict) -> list[str]:
    f = review["file"]
    lines = [
        f"판별 일시: {review['reviewed_at']}",
        f"형식: {f['format']}   크기: {f['size']:,}바이트   추출: {f['chars']:,}자",
        f"SHA-256: {f['sha256']}",
        f"적용 기준: 기준팩 {review['criteria_version']} / 프로그램 {review['app_version']} / {review['mode']}",
    ]
    return lines


def notice_lines(review: dict) -> list[str]:
    """유의사항·기준 알림·추출 경고를 한 목록으로 모은다."""
    lines = list(review.get("notes") or [])
    lines += [f"[기준] {n}" for n in review.get("criteria_notes") or []]
    lines += [f"[추출] {w}" for w in review.get("warnings") or []]
    hidden = len(review["findings"])
    total = sum((review.get("finding_counts") or {}).values())
    if total > hidden:
        lines.append(f"탐지 {total}건 중 {hidden}건만 기록함(규칙별 상한 초과분 생략)")
    return lines


def history_row(review: dict) -> list[str]:
    by = {v["purpose"]: v["verdict"] for v in review["verdicts"]}
    return [review["reviewed_at"].replace("T", " ")[:19], review["file"]["name"], review["grade_name"],
            by.get("publish", ""), by.get("commercial_ai", ""), by.get("internal_ai_training", ""),
            by.get("external_provision", ""), review["criteria_version"]]


def document_rows(pack: CriteriaPack) -> list[list[str]]:
    built = pack.lock.get("documents", {})
    rows = []
    for d in pack.documents.values():
        info = built.get(d.id)
        count = str(info["clauses"]) if info else ("-" if d.usage == "미사용" else "미빌드")
        rows.append([d.title, d.issuer, d.kind, d.status,
                     d.effective_date.isoformat() if d.effective_date else "-",
                     d.usage, count, d.note])
    return rows


def rule_rows(pack: CriteriaPack) -> list[list[str]]:
    """기준 화면의 규칙 표: 정규식 규칙, 이름 탐지, 직무상 공개 이름, 문맥 판단 주제."""
    rows = [[r.id, r.category, r.name, r.grade or "참고", basis_text(pack, r.basis)] for r in pack.rules]
    if pack.names:
        n = pack.names
        rows.append([n.get("id", "PI-NAME"), n.get("category", "B"),
                     n.get("name", "사람 이름") + " - 성씨·문맥 기반(names.yaml)",
                     n.get("grade") or "참고", basis_text(pack, n.get("basis") or [])])
        pub = n.get("public") or {}
        if pub.get("roles"):
            rows.append([pub.get("id", "PUB-NAME"), n.get("category", "B"),
                         pub.get("name", "직무상 공개되는 이름") + " - 공직 호칭 기반(names.yaml)",
                         "참고", basis_text(pack, pub.get("basis") or [])])
    ctx = pack.context or {}
    rows += [[t["id"], t.get("category", ""), t["name"] + " - 언어모델 문맥 판단(context.yaml)",
              f"{t.get('grade', ctx.get('grade', 'S'))}(확인필요)", basis_text(pack, t.get("basis") or [])]
             for t in ctx.get("topics", [])]
    return rows
