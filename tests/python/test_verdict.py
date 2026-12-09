from app.models import Finding
from app.verdict.engine import decide, estimate_grade


def finding(rule_id="PI-RRN", grade="S", certainty="확정"):
    return Finding(rule_id, "B", "n", grade, certainty, [], "문단 1", "body", "***")


def verdicts(decision):
    return {v["purpose"]: v["verdict"] for v in decision["verdicts"]}


def test_grade_is_highest_of_findings():
    assert estimate_grade([]) == "O"
    assert estimate_grade([finding(grade=None)]) == "O"                    # 참고 항목은 영향 없음
    assert estimate_grade([finding(certainty="확인필요")]) == "S?"
    assert estimate_grade([finding(certainty="확인필요"), finding()]) == "S"
    assert estimate_grade([finding(), finding("MARK-SECRET", "C")]) == "C"


def test_open_grade_allows_everything(pack):
    d = decide([], pack.policy, "ok", "")
    assert d["grade"] == "O" and set(verdicts(d).values()) == {"가능"}


def test_sensitive_grade_matrix(pack):
    d = decide([finding()], pack.policy, "ok", "")
    assert verdicts(d) == {"publish": "불가", "commercial_ai": "불가",
                           "internal_ai_training": "조건부", "external_provision": "조건부"}
    cond = {v["purpose"]: v["condition"] for v in d["verdicts"]}
    assert "사전보고" in cond["internal_ai_training"]


def test_suspected_sensitive_is_conditional(pack):
    d = decide([finding("PI-EMAIL", certainty="확인필요")], pack.policy, "ok", "")
    assert d["grade"] == "S?" and set(verdicts(d).values()) == {"조건부"}


def test_secret_marking_halts_all_purposes(pack):
    d = decide([finding("MARK-DAEOEBI", "C")], pack.policy, "ok", "")
    assert d["grade"] == "C" and set(verdicts(d).values()) == {"불가"}
    assert "보안업무규정" in d["verdicts"][0]["condition"]


def test_unreadable_file_is_undecidable(pack):
    d = decide([], pack.policy, "failed", "암호가 설정된 문서")
    assert d["grade"] is None and set(verdicts(d).values()) == {"판정불가"}


def test_partial_extraction_never_yields_possible(pack):
    d = decide([], pack.policy, "partial", "3쪽 중 1쪽은 글자가 거의 없음")
    assert d["grade"] == "O" and set(verdicts(d).values()) == {"조건부"}
    assert any("검토하지 못함" in n for n in d["notes"])


def test_aggregation_warning(pack):
    d = decide([finding("PI-EMAIL", certainty="확인필요")], pack.policy, "ok", "", {"PI-EMAIL": 60})
    assert any("집합" in n for n in d["notes"])
    assert d["aggregation_basis"][0]["ref"] == "keco-cyber#제41조의2"
    assert not decide([], pack.policy, "ok", "", {"SYS-IP": 60})["notes"]


def test_unreadable_file_with_only_reference_findings_stays_undecidable(pack):
    # 스캔본 PDF의 문서 속성(작성자)만 읽힌 경우
    d = decide([finding("META-PERSON", grade=None)], pack.policy, "failed", "스캔본 추정")
    assert d["grade"] is None and set(verdicts(d).values()) == {"판정불가"}


def test_unreadable_body_but_graded_metadata_finding_is_not_possible(pack):
    d = decide([finding()], pack.policy, "failed", "스캔본 추정")
    assert d["grade"] == "S" and "가능" not in verdicts(d).values()
