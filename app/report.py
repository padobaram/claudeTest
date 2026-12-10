"""검토 결과서(텍스트)."""
from __future__ import annotations

from app.criteria.pack import CriteriaPack
from app.notice import INTERNAL_NOTICE
from app.simple import render_lines

DISCLAIMER = ("이 결과는 프로그램의 자동 추정이며, 외부 공개·활용 전에 "
              "분임사이버보안담당관 등 담당자의 확인이 필요합니다.")


def _basis(pack: CriteriaPack, basis: list[dict]) -> str:
    return "; ".join(pack.describe_ref(b) for b in basis) or "-"


def render(review: dict, pack: CriteriaPack, max_findings: int = 30) -> str:
    f = review["file"]
    out = [
        "=" * 72,
        "문서 외부 공개·활용 적합성 검토 결과",
        "=" * 72,
        f"판별 일시   : {review['reviewed_at']}",
        f"파일명      : {f['name']}",
        f"형식 / 크기 : {f['format']} / {f['size']:,}바이트 / 추출 {f['chars']:,}자",
        f"SHA-256     : {f['sha256']}",
        f"적용 기준   : 기준팩 {review['criteria_version']} / 프로그램 {review['app_version']}",
        f"동작 모드   : {review['mode']}",
        "",
        *render_lines(review),
        "",
        "-" * 72,
        "자세한 결과",
        "-" * 72,
        f"추정 등급   : {review['grade_name']}",
        "",
        "[활용 목적별 판정]",
    ]
    for v in review["verdicts"]:
        out.append(f"  - {v['name']}: {v['verdict']}")
        if v["condition"]:
            out.append(f"      조건·사유: {v['condition']}")
        if v["basis"]:
            out.append(f"      근거: {_basis(pack, v['basis'])}")
    for title, key in (("[유의사항]", "notes"), ("[적용 기준 관련 알림]", "criteria_notes"),
                       ("[추출 경고]", "warnings")):
        if review.get(key):
            out += ["", title] + [f"  - {n}" for n in review[key]]
    if review.get("aggregation_basis"):
        out.append(f"      근거: {_basis(pack, review['aggregation_basis'])}")
    if review["members"]:
        out += ["", "[압축파일 내부]"]
        for m in review["members"]:
            tail = f" ({m['reason']})" if m["reason"] else ""
            out.append(f"  - {m['name']}: {m['format']}, 탐지 {m['findings']}건{tail}")
    findings = review["findings"]
    out += ["", f"[탐지 항목] 기록 {len(findings)}건"]
    if review["finding_counts"]:
        out.append("  규칙별 건수: " + ", ".join(
            f"{rid} {n}" for rid, n in sorted(review["finding_counts"].items())))
    for item in findings[:max_findings]:
        grade = item["grade"] or "참고"
        where = f"{item['member']} > {item['location']}" if item["member"] else item["location"]
        out.append(f"  - [{item['category']}/{grade}/{item['certainty']}] {item['name']}: "
                   f"{item['masked']}  @ {where}")
        if item["basis"]:
            out.append(f"      근거: {_basis(pack, item['basis'])}")
    if len(findings) > max_findings:
        out.append(f"  ... 외 {len(findings) - max_findings}건")
    out += ["", DISCLAIMER, INTERNAL_NOTICE, ""]
    return "\n".join(out)
