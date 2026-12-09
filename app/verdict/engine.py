"""탐지 결과로 등급을 추정하고 활용 목적별 판정을 낸다."""
from __future__ import annotations

from app.models import STATUS_FAILED, STATUS_OK, Finding

GRADE_ORDER = {"O": 0, "S?": 1, "S": 2, "C": 3}
GRADE_NAMES = {"O": "공개(O) 추정", "S?": "민감(S) 의심 - 확인 필요",
               "S": "민감(S) 추정", "C": "기밀(C) 추정", None: "추정 불가"}
UNDECIDABLE = "판정불가"


def effective_grade(f: Finding) -> str | None:
    if f.grade is None:
        return None
    if f.grade == "S" and f.certainty != "확정":
        return "S?"
    return f.grade


def estimate_grade(findings: list[Finding]) -> str:
    grade = "O"
    for f in findings:
        g = effective_grade(f)
        if g and GRADE_ORDER[g] > GRADE_ORDER[grade]:
            grade = g
    return grade


def decide(findings: list[Finding], policy: dict, extract_status: str,
           extract_reason: str, rule_counts: dict[str, int] | None = None) -> dict:
    """{'grade', 'grade_name', 'verdicts': [...], 'notes': [...]} 를 돌려준다."""
    notes: list[str] = []
    rule_counts = rule_counts or {}
    halted = sorted({f.rule_id for f in findings} & set(policy.get("halt_rules", [])))

    # 본문을 읽지 못했고 등급에 영향을 주는 탐지도 없으면 판정하지 않는다.
    # (문서 속성의 작성자 같은 참고 항목만으로 '공개 추정'이 되어서는 안 된다)
    graded = [f for f in findings if effective_grade(f)]
    if extract_status == STATUS_FAILED and not graded:
        return {
            "grade": None, "grade_name": GRADE_NAMES[None],
            "verdicts": [{"purpose": p["id"], "name": p["name"], "verdict": UNDECIDABLE,
                          "condition": extract_reason, "basis": []}
                         for p in policy["purposes"]],
            "notes": [f"내용을 읽을 수 없어 판정하지 못함: {extract_reason}"],
        }

    grade = estimate_grade(findings)

    agg = policy.get("aggregation") or {}
    prefix, threshold = agg.get("rule_prefix", ""), int(agg.get("threshold", 0))
    personal = sum(n for rid, n in rule_counts.items() if prefix and rid.startswith(prefix))
    aggregation_hit = bool(threshold) and personal >= threshold
    if aggregation_hit:
        notes.append(f"개인 식별정보가 {personal}건 탐지됨: 집합·결합에 따른 등급 상향 검토 필요")

    incomplete = extract_status != STATUS_OK
    if incomplete:
        notes.append(f"일부 내용을 검토하지 못함: {extract_reason}")

    verdicts = []
    for p in policy["purposes"]:
        verdict = p["verdict"][grade]
        condition = (p.get("conditions") or {}).get(grade, "")
        if halted:
            verdict, condition = "불가", "비밀·대외비 표시가 있어 이 프로그램의 검토 대상이 아님(보안업무규정에 따름)"
        elif incomplete and verdict == "가능":
            verdict, condition = "조건부", "검토하지 못한 부분을 사람이 확인"
        verdicts.append({"purpose": p["id"], "name": p["name"], "verdict": verdict,
                         "condition": condition, "basis": p.get("basis", [])})
    return {"grade": grade, "grade_name": GRADE_NAMES[grade], "verdicts": verdicts,
            "notes": notes, "aggregation_basis": agg.get("basis", []) if aggregation_hit else []}
