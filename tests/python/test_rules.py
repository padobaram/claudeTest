import pytest

from app.detectors.rules import Rule, RuleDetector, RuleError
from app.models import PART_METADATA, ExtractResult, Segment
from tests.python.conftest import make_rrn


def detect(pack, text, part="body", location="문단 1"):
    result = ExtractResult("t", "text", segments=[Segment(text, location, part)])
    return RuleDetector(pack.rules).detect(result)


def ids(findings):
    return {f.rule_id for f in findings}


def test_rrn_detected_and_masked(pack):
    rrn = make_rrn()
    found = detect(pack, f"신청인 주민등록번호 {rrn} 입니다")
    hit = [f for f in found if f.rule_id == "PI-RRN"]
    assert len(hit) == 1
    assert hit[0].grade == "S" and hit[0].certainty == "확정"
    assert rrn not in hit[0].masked and "******" in hit[0].masked
    assert any(b["ref"] == "pipa#제24조의2" for b in hit[0].basis)


def test_rrn_without_hyphen_needs_valid_checksum(pack):
    good = make_rrn().replace("-", "")
    assert "PI-RRN-NOHYPHEN" in ids(detect(pack, f"번호 {good}"))
    assert "PI-RRN-NOHYPHEN" not in ids(detect(pack, "관리번호 9001011234560"))


def test_long_digit_run_is_not_rrn(pack):
    assert not ids(detect(pack, "문서번호 20261209-1234567890")) & {"PI-RRN", "PI-RRN-NOHYPHEN"}


def test_marking_only_in_short_line(pack):
    assert "MARK-DAEOEBI" in ids(detect(pack, "대 외 비"))
    assert "MARK-DAEOEBI" in ids(detect(pack, "본문 첫 줄입니다 길게 씁니다 길게 길게 길게 길게 길게 길게\n[대외비]"))
    long_line = "대외비의 전자적 처리에 관한 사항은 이 지침에서 정하는 바에 따르며 세부 사항은 별도로 정한다."
    assert "MARK-DAEOEBI" not in ids(detect(pack, long_line))


def test_marking_ignores_lines_that_only_mention_it(pack):
    # 기준 문서 자체에서 나온 실제 오탐 사례: 표 칸과 조문의 호
    for line in ["비밀․대외비", "기밀(비밀·대외비 제외)·민감등급 업무정보",
                 "1. 비밀ㆍ대외비를 유통ㆍ관리하기 위한 정보통신망 또는 정보시스템 구축", "Ⅱ급비밀 취급 인가"]:
        assert not ids(detect(pack, line)) & {"MARK-DAEOEBI", "MARK-SECRET"}, line
    assert "MARK-DAEOEBI" in ids(detect(pack, "대외비(2027.12.31.까지)"))
    assert "MARK-SECRET" in ids(detect(pack, "< Ⅲ급비밀 >"))


def test_secret_marking(pack):
    assert "MARK-SECRET" in ids(detect(pack, "Ⅱ급비밀"))
    assert "MARK-SECRET" in ids(detect(pack, "3급 비밀"))


def test_nonpublic_field(pack):
    assert "MARK-NONPUBLIC-FIELD" in ids(detect(pack, "시행 2026.12.9. 공개구분: 비공개(6호)"))
    assert "MARK-NONPUBLIC" in ids(detect(pack, "[비공개]"))
    assert "MARK-NONPUBLIC" not in ids(detect(pack, "비공개 대상 정보의 범위를 설명한다"))


def test_contact_info_needs_check(pack):
    found = detect(pack, "담당자 010-1234-5678, gildong@example.org")
    by = {f.rule_id: f for f in found}
    assert by["PI-MOBILE"].certainty == "확인필요"
    assert by["PI-EMAIL"].certainty == "확인필요"
    assert "1234" not in by["PI-MOBILE"].masked


def test_account_requires_context(pack):
    assert "PI-ACCOUNT" in ids(detect(pack, "입금 계좌: 123-456-789012"))
    assert "PI-ACCOUNT" not in ids(detect(pack, "사업기간 2026-01-31"))


def test_passport_requires_context(pack):
    assert "PI-PASSPORT" in ids(detect(pack, "여권번호 M12345678"))
    assert "PI-PASSPORT" not in ids(detect(pack, "모델명 M12345678"))


def test_card_number_luhn(pack):
    assert "PI-CARD" in ids(detect(pack, "카드 4111-1111-1111-1111"))
    assert "PI-CARD" not in ids(detect(pack, "카드 4111-1111-1111-1112"))


def test_system_info(pack):
    found = detect(pack, "DB 서버 10.20.30.40 접속, password=Abcd1234!")
    by = {f.rule_id: f for f in found}
    assert by["SYS-IP"].masked == "10.20.***.***" and by["SYS-IP"].certainty == "확정"
    assert by["SYS-CREDENTIAL"].masked == "********"
    assert "SYS-IP" not in ids(detect(pack, "localhost 127.0.0.1"))
    assert "SYS-CONFIG-KEYWORD" in ids(detect(pack, "붙임: 정보통신망 구성도 1부"))
    assert "SYS-PRIVATE-KEY" in ids(detect(pack, "-----BEGIN RSA PRIVATE KEY-----"))


def test_other_categories(pack):
    assert "NA-REQUEST" in ids(detect(pack, "국회 요구자료 제출"))
    assert "GEO-COORDINATE" in ids(detect(pack, "시설 좌표: 37.566535, 126.977969"))


def test_metadata_rule_only_on_person_fields(pack):
    author = detect(pack, "홍길동", PART_METADATA, "문서 속성 'author'")
    title = detect(pack, "업무 보고", PART_METADATA, "문서 속성 'title'")
    assert "META-PERSON" in ids(author) and author[0].grade is None
    assert "META-PERSON" not in ids(title)
    assert "META-PERSON" not in ids(detect(pack, "홍길동"))


def test_clean_text_has_no_findings(pack):
    text = "한국환경공단은 2026년 탄소중립 이행 실적을 다음과 같이 공개합니다. 문의: 대표전화 032-590-4000"
    assert detect(pack, text) == []


def test_duplicate_hits_recorded_once(pack):
    rrn = make_rrn()
    found = [f for f in detect(pack, f"{rrn} 그리고 다시 {rrn}") if f.rule_id == "PI-RRN"]
    assert len(found) == 1


def test_rule_definition_errors():
    base = {"id": "X", "category": "B", "name": "n", "pattern": "a", "grade": "S",
            "basis": [{"ref": "pipa#제2조"}]}
    Rule.from_dict(base)
    with pytest.raises(RuleError):
        Rule.from_dict({**base, "pattern": "("})
    with pytest.raises(RuleError):
        Rule.from_dict({**base, "validator": "없는검증"})
    with pytest.raises(RuleError):
        Rule.from_dict({**base, "grade": "Z"})
    with pytest.raises(RuleError):
        Rule.from_dict({**base, "basis": []})       # 근거 없는 등급 규칙 금지
    with pytest.raises(RuleError):
        Rule.from_dict({k: v for k, v in base.items() if k != "pattern"})


def test_person_mask_hides_middle_of_korean_names():
    from app.detectors.masking import MASKERS

    assert MASKERS["person"]("홍길동") == "홍*동" and MASKERS["person"]("남궁민수") == "남**수"
    assert MASKERS["person"]("이산") == "이*"
    assert MASKERS["person"]("ADMIN") == "AD***"                        # 이름 꼴이 아니면 일반 가림
