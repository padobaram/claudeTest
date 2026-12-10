"""한눈에 보기(단순 결론) 시험."""
from app.pipeline import review_bytes
from app.report import render
from app.simple import render_lines, short_label, simplify
from tests.python.conftest import hwpx_bytes, make_rrn


def test_clean_document_is_green(pack):
    s = simplify(review_bytes("공지.txt", "환경의 날 행사를 개최합니다.".encode(), pack))
    assert (s["level"], s["headline"]) == ("green", "외부 공개 가능")
    assert s["reasons"] == [] and "담당자" in s["action"]            # 가능이어도 담당자 확인은 안내한다
    assert [p["verdict"] for p in s["purposes"]] == ["가능"] * 4
    assert s["purposes"][1]["name"] == "챗GPT 등 외부 AI에 입력"


def test_confirmed_personal_data_is_red(pack):
    review = review_bytes("명단.hwpx", hwpx_bytes([f"신청인 {make_rrn()}"]), pack)
    s = simplify(review)
    assert (s["level"], s["headline"]) == ("red", "외부 공개 불가")
    assert any("주민등록번호" in r and "1건" in r and "확인 필요" not in r for r in s["reasons"])
    assert short_label(review) == "외부 공개 불가"


def test_suspected_content_is_yellow_and_says_not_yet(pack):
    review = review_bytes("연락처.txt", "담당자 성명: 홍길동".encode(), pack)
    s = simplify(review)
    assert (s["level"], s["headline"]) == ("yellow", "확인 후 공개 가능")
    assert "바로 공개하면 안 됩니다" in s["detail"]
    assert any("사람 이름" in r and r.endswith("확인 필요") for r in s["reasons"])


def test_unreadable_file_is_gray(pack):
    review = review_bytes("스캔.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, pack)
    s = simplify(review)
    assert s["level"] == "gray" and short_label(review) == "판정 불가"
    assert {p["verdict"] for p in s["purposes"]} == {"판정 불가"}


def test_secret_marking_points_to_security_office(pack):
    s = simplify(review_bytes("계획.txt", "대외비\n\n사업 계획".encode(), pack))
    assert s["level"] == "red" and "보안담당부서" in s["action"]


def test_partial_extraction_reason_and_llm_wording(pack):
    review = review_bytes("a.txt", "공지".encode(), pack)
    review["verdicts"][0]["verdict"] = "조건부"
    review["notes"] = ["일부 내용을 검토하지 못함: 3쪽은 글자가 거의 없음"]
    review["findings"] = [{"rule_id": "CTX-AUDIT", "name": "감사 정보", "grade": "S", "certainty": "확인필요"},
                          {"rule_id": "META-PERSON", "name": "작성자", "grade": None, "certainty": "확정"}]
    review["finding_counts"] = {"CTX-AUDIT": 2, "META-PERSON": 1}
    s = simplify(review)
    assert s["reasons"] == ["감사 정보 2건 - 언어모델이 의심한 내용, 확인 필요",
                            "일부 내용을 검토하지 못함: 3쪽은 글자가 거의 없음"]      # 참고 항목은 이유가 아니다


def test_long_reason_list_is_capped(pack):
    review = review_bytes("a.txt", "공지".encode(), pack)
    review["notes"] = [f"유의 {i}" for i in range(8)]
    s = simplify(review)
    assert len(s["reasons"]) == 5 and s["more"] == 3
    assert "그 밖에 3건" in "\n".join(render_lines(review))


def test_report_starts_with_simple_result_and_keeps_details(pack):
    text = render(review_bytes("명단.hwpx", hwpx_bytes([f"신청인 {make_rrn()}"]), pack), pack)
    assert text.index("[한눈에 보기]") < text.index("× 외부 공개 불가") < text.index("자세한 결과")
    assert text.index("자세한 결과") < text.index("[활용 목적별 판정]") < text.index("[탐지 항목]")
    assert "할 일:" in text and "근거:" in text


def test_simplify_never_changes_the_verdict(pack):
    review = review_bytes("명단.hwpx", hwpx_bytes([f"신청인 {make_rrn()}"]), pack)
    before = [dict(v) for v in review["verdicts"]]
    simplify(review)
    assert review["verdicts"] == before


def test_unread_parts_only_gets_its_own_wording(pack):
    review = review_bytes("a.txt", "공지".encode(), pack)
    for v in review["verdicts"]:
        v["verdict"] = "조건부"
    review["notes"] = ["일부 내용을 검토하지 못함: 3쪽은 글자가 거의 없음"]
    s = simplify(review)
    assert s["headline"] == "확인 후 공개 가능" and "읽지 못한 부분" in s["detail"]
    assert "직접 확인" in s["action"] and "비공개 대상인지" not in s["action"]
