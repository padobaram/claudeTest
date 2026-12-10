"""검토 결과를 처음 쓰는 사람도 바로 알아볼 수 있게 줄인다(한눈에 보기).

판정 자체를 바꾸지 않는다. 이미 내려진 목적별 판정을 쉬운 말과 색으로 옮길 뿐이다.
화면(Qt)과 결과서가 함께 쓴다.
"""
from __future__ import annotations

LEVELS = {
    "가능": {"level": "green", "mark": "○", "color": "#1b7f3b", "headline": "외부 공개 가능",
           "detail": "문제가 될 내용을 찾지 못했습니다.",
           "action": "공개하기 전에 담당자(분임사이버보안담당관 등)의 확인을 받으세요."},
    "조건부": {"level": "yellow", "mark": "△", "color": "#b26a00", "headline": "확인 후 공개 가능",
            "detail": "확인이 필요한 내용이 있습니다. 지금 상태로 바로 공개하면 안 됩니다.",
            "action": "아래 항목이 실제로 비공개 대상인지 담당자와 확인하세요. "
                      "해당하지 않으면 공개할 수 있고, 해당하면 가리거나 지운 뒤 다시 검토하세요."},
    "불가": {"level": "red", "mark": "×", "color": "#c62828", "headline": "외부 공개 불가",
           "detail": "공개하면 안 되는 내용이 들어 있습니다.",
           "action": "아래 내용을 지우거나 가린(비식별 처리) 뒤 다시 검토하세요."},
    "판정불가": {"level": "gray", "mark": "?", "color": "#616161", "headline": "판정 불가 - 사람이 직접 확인",
             "detail": "프로그램이 이 파일의 내용을 읽지 못했습니다.",
             "action": "공개 가능 여부를 담당자가 직접 검토해야 합니다."},
}
SIMPLE_WORDS = {"가능": "가능", "조건부": "확인 후 가능", "불가": "불가", "판정불가": "판정 불가"}
PURPOSE_NAMES = {
    "publish": "홈페이지 등 외부 공개",
    "commercial_ai": "챗GPT 등 외부 AI에 입력",
    "internal_ai_training": "기관 내부 AI 학습에 사용",
    "external_provision": "외부 기관·업체에 제공",
}
_ORDER = ["가능", "조건부", "불가", "판정불가"]
HALT_ACTION = "비밀·대외비 표시가 있는 문서는 이 프로그램의 검토 대상이 아닙니다. 보안담당부서에 문의하세요."
MAX_REASONS = 5


def _reasons(review: dict) -> list[str]:
    """등급에 영향을 준 탐지를 항목별로 묶어 쉬운 문장으로 만든다."""
    counts = review.get("finding_counts") or {}
    groups: dict[str, dict] = {}
    for f in review.get("findings") or []:
        if not f.get("grade"):                      # 참고 항목은 이유로 들지 않는다
            continue
        g = groups.setdefault(f["rule_id"], {"name": f["name"], "sure": False, "llm": False})
        g["sure"] = g["sure"] or f["certainty"] != "확인필요"
        g["llm"] = g["llm"] or f["rule_id"].startswith("CTX-")
    lines = []
    for rule_id, g in sorted(groups.items(), key=lambda kv: (not kv[1]["sure"], kv[1]["llm"], kv[0])):
        tail = "" if g["sure"] else (" - 언어모델이 의심한 내용, 확인 필요" if g["llm"] else " - 확인 필요")
        lines.append(f"{g['name']} {counts.get(rule_id, 1)}건{tail}")
    lines += list(review.get("notes") or [])
    lines += list(review.get("warnings") or [])
    return lines


def simplify(review: dict) -> dict:
    """{'level','mark','color','headline','detail','action','purposes','reasons','more'}"""
    verdicts = review.get("verdicts") or []
    by = {v["purpose"]: v["verdict"] for v in verdicts}
    # 대표 판정은 '외부 공개'. 그 목적이 없는 기준팩이면 가장 엄격한 판정을 쓴다.
    main = by.get("publish") or max(by.values(), key=_ORDER.index, default="판정불가")
    out = dict(LEVELS[main])
    if any("비밀·대외비" in (v.get("condition") or "") for v in verdicts):
        out["action"] = HALT_ACTION
    out["purposes"] = [{"name": PURPOSE_NAMES.get(v["purpose"], v["name"]),
                        "verdict": SIMPLE_WORDS[v["verdict"]],
                        "mark": LEVELS[v["verdict"]]["mark"], "color": LEVELS[v["verdict"]]["color"]}
                       for v in verdicts]
    graded = any(f.get("grade") for f in review.get("findings") or [])
    if main == "조건부" and not graded:      # 탐지는 없고 읽지 못한 부분만 있는 경우
        out["detail"] = "문제가 될 내용은 찾지 못했지만, 프로그램이 읽지 못한 부분이 있습니다."
        out["action"] = ("읽지 못한 부분(그림·스캔 쪽 등)을 직접 확인하세요. "
                         "문제가 없으면 담당자 확인 후 공개할 수 있습니다.")
    reasons = _reasons(review)
    out["reasons"], out["more"] = reasons[:MAX_REASONS], max(0, len(reasons) - MAX_REASONS)
    return out


def render_lines(review: dict) -> list[str]:
    """결과서 맨 위에 넣는 글."""
    s = simplify(review)
    out = ["[한눈에 보기]", f"  결과: {s['mark']} {s['headline']}", f"        {s['detail']}", ""]
    out += [f"  {p['mark']} {p['name']}: {p['verdict']}" for p in s["purposes"]]
    if s["reasons"]:
        out += ["", "  이유"] + [f"   - {r}" for r in s["reasons"]]
        if s["more"]:
            out.append(f"   - 그 밖에 {s['more']}건(아래 자세한 결과 참고)")
    out += ["", f"  할 일: {s['action']}"]
    return out


def short_label(review: dict) -> str:
    """파일 목록에 붙이는 짧은 표시."""
    return simplify(review)["headline"].split(" - ")[0]
