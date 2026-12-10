"""사람 이름 탐지 시험. 이름은 모두 지어낸 것이다."""
import io

import pytest

from app.detectors.names import NameDetector, mask_name
from app.extractors import extract_bytes
from app.models import ExtractResult, Segment
from app.pipeline import review_bytes
from tests.python.conftest import hwpx_bytes, hwpx_table_bytes, make_rrn


@pytest.fixture(scope="module")
def detector(pack):
    return NameDetector(pack.names)


def found(detector, *texts):
    result = ExtractResult("t", "text", segments=[Segment(t, f"문단 {i}") for i, t in enumerate(texts, 1)])
    return [f.masked for f in detector.detect(result)]


def test_mask_name():
    assert mask_name("홍길동") == "홍*동"
    assert mask_name("김구") == "김*"
    assert mask_name("남궁민수") == "남**수"


# ------------------------------------------------------------ 이름 꼴
def test_name_shape(detector):
    assert detector.as_name("홍길동") == "홍길동"
    assert detector.as_name("김구") == "김구"
    assert detector.as_name("남궁민수") == "남궁민수"
    assert detector.as_name("홍길동은") == "홍길동"          # 조사 제거
    assert detector.as_name("김철수영") is None             # 단성은 세 글자까지
    assert detector.as_name("뷁길동") is None               # 성씨가 아님
    assert detector.as_name("이용자") is None               # 성씨로 시작하지만 일반 낱말
    assert detector.as_name("Hong") is None


# ------------------------------------------------------------ 문맥별 탐지
@pytest.mark.parametrize("text", [
    "성명: 홍길동", "성 명  홍길동", "이름 : 홍길동", "담당자 홍길동", "신청인(홍길동)",
    "예금주: 홍길동", "대표자 홍길동 (인)",
])
def test_label_before_name(detector, text):
    assert found(detector, text) == ["홍*동"]


@pytest.mark.parametrize("text", [
    "홍길동 과장이 보고함", "홍길동 주무관", "홍길동씨에게 통보", "환경부 과장 홍길동", "위원장 홍길동",
])
def test_title_next_to_name(detector, text):
    assert found(detector, text) == ["홍*동"]


def test_name_with_other_identifier_on_same_line(detector):
    assert found(detector, f"홍길동 {make_rrn()} 010-1234-5678") == ["홍*동"]
    assert found(detector, "김철수 chulsoo@example.org") == ["김*수"]
    # 다른 줄에 있는 식별정보는 근거로 삼지 않는다
    assert found(detector, "홍길동\n010-1234-5678") == []


def test_label_in_previous_segment(detector):
    # 한글 문서의 가로형 서식: '성명' 칸 다음 칸
    assert found(detector, "성 명", "홍길동", "소속", "환경부") == ["홍*동"]


def test_two_letter_name_needs_label(detector):
    assert found(detector, "성명: 김구") == ["김*"]
    assert found(detector, "김구 010-1234-5678") == []          # 두 글자는 동반 정보만으로는 잡지 않는다
    assert found(detector, "담당자 김구") == []                 # 구분 기호 없는 이름표도 마찬가지


def test_double_surname(detector):
    assert found(detector, "신청인 남궁민수") == ["남**수"]


def test_several_names_in_one_line(detector):
    assert found(detector, "참석: 홍길동 과장, 김철수 주무관, 이영희 연구원") == ["홍*동", "김*수", "이*희"]


# ------------------------------------------------------------ 오탐 방지
@pytest.mark.parametrize("text", [
    "이용자 010-1234-5678 로 문의",                 # 일반 낱말 + 전화
    "담당자 연락처는 다음과 같다",                   # 이름표 뒤가 일반 낱말
    "성명 미기재 시 반려",
    "고객 정보 조회 화면",
    "한국환경공단은 2026년 탄소중립 이행 실적을 공개한다",
    "정보화 사업 추진 계획",
    "이사회 위원장 선임 안건",
    "문의 : 대표전화 032-590-4000",
    "홍길동전은 조선 시대 소설이다",                 # 문맥 없는 이름 꼴 낱말
    # 아래는 기준 문서(법령·지침)에서 실제로 나온 오탐 사례
    "대표자 명의의 확약서를 제출하여야 한다",
    "개인정보 보호책임자 또는 담당자 하에 두는 조직",
    "위원회의 위원 중 당연직 위원은 다음과 같다",
    "인증심사원 자격 요건", "부위원장 1명을 둔다", "담당 제품 목록", "위원 위촉 절차",
    "책임자 여부가 불분명한 경우", "대상자 이내의 범위", "신청자 정하여 고시하는 사항",
    "그 사람은 대표 하는 자로 본다", "담당자 방대한 자료",
])
def test_no_false_positive(detector, text):
    assert found(detector, text) == []


def test_prose_candidates_need_common_name_syllables(detector):
    assert found(detector, "담당자 김뷁수") == []                 # 문장 속: 이름에 드문 글자
    assert found(detector, "성명: 김뷁수") == ["김*수"]           # 구분 기호가 있으면 꼴만 본다
    assert detector.as_name("홍길동", strict=True) == "홍길동"
    assert detector.as_name("김구", strict=True) is None          # 문장 속 두 글자는 잡지 않는다
    assert detector.as_name("사람은") is None                     # 낱말 + 조사


def test_metadata_is_left_to_meta_rule(detector):
    result = ExtractResult("t", "text", segments=[Segment("성명: 홍길동", "문서 속성 'title'", "metadata")])
    assert detector.detect(result) == []


# ------------------------------------------------------------ 표
def test_xlsx_name_column_even_with_empty_cells(detector):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "명단"
    ws.append(["번호", "소속", "성명", "비고"])
    ws.append([1, "환경부", "홍길동", None])
    ws.append([2, None, "김철수", "신규"])       # 빈 칸이 있어도 열 위치가 밀리지 않아야 한다
    ws.append([3, "공단", "합계", None])         # 이름 열에 있어도 일반 낱말은 제외
    ws.append([4, "박영수", "이영희", None])     # 이름 열이 아닌 칸의 이름 꼴은 잡지 않는다
    buf = io.BytesIO()
    wb.save(buf)
    findings = detector.detect(extract_bytes("a.xlsx", buf.getvalue()))
    assert [(f.masked, f.location) for f in findings] == [
        ("홍*동", "시트 '명단' 2행"), ("김*수", "시트 '명단' 3행"), ("이*희", "시트 '명단' 5행")]
    assert detector.last_counts == {"PI-NAME": 3}


def test_csv_name_column(detector):
    data = "신청자,전화,메모\n홍길동,02-123-4567,\n,02-000-0000,이름 없음\n김철수,,재신청\n".encode("utf-8")
    r = extract_bytes("신청.csv", data)
    assert r.segments[1].cells == ["홍길동", "02-123-4567", ""]
    assert [f.masked for f in detector.detect(r)] == ["홍*동", "김*수"]


def test_docx_table_name_column(detector):
    import docx

    d = docx.Document()
    table = d.add_table(rows=3, cols=2)
    for r, (a, b) in enumerate([("직위", "성명"), ("과장", "홍길동"), ("대리", "김철수")]):
        table.cell(r, 0).text, table.cell(r, 1).text = a, b
    buf = io.BytesIO()
    d.save(buf)
    assert [f.masked for f in detector.detect(extract_bytes("a.docx", buf.getvalue()))] == ["홍*동", "김*수"]


def test_hwpx_table_column_and_form_layout(detector):
    # 세로형: 열 제목 아래로 이름이 이어진다
    r = extract_bytes("a.hwpx", hwpx_table_bytes([["연번", "성명", "소속"], ["1", "홍길동", "환경부"],
                                                  ["2", "김철수", "공단"]]))
    assert r.segments[4].cell[1:] == (1, 1)                 # (행, 열) 좌표가 읽힌다
    assert [f.masked for f in detector.detect(r)] == ["홍*동", "김*수"]
    # 가로형: 이름표 칸 오른쪽 칸
    r = extract_bytes("b.hwpx", hwpx_table_bytes([["성 명", "이영희", "생년월일", "1990. 1. 1."]]))
    assert [f.masked for f in detector.detect(r)] == ["이*희"]


def test_form_row_does_not_turn_into_name_column(detector):
    segs = [Segment("담당자 | 홍길동", "시트 'A' 1행", cells=["담당자", "홍길동"]),
            Segment("소항목 | 점검사항", "시트 'A' 2행", cells=["소항목", "점검사항"]),
            Segment("조민서 | 비고", "시트 'A' 3행", cells=["조민서", "비고"])]
    result = ExtractResult("t", "xlsx", segments=segs)
    assert [f.masked for f in detector.detect(result)] == ["홍*동"]


def test_tables_do_not_leak_columns_between_sheets(detector):
    segs = [Segment("성명 | 부서", "시트 'A' 1행", cells=["성명", "부서"]),
            Segment("홍길동 | 총무", "시트 'A' 2행", cells=["홍길동", "총무"]),
            Segment("김철수 | 총무", "시트 'B' 1행", cells=["김철수", "총무"])]   # 다른 시트: 제목 없음
    result = ExtractResult("t", "xlsx", segments=segs)
    assert [f.masked for f in detector.detect(result)] == ["홍*동"]


# ------------------------------------------------------------ 전체 흐름
def test_names_only_document_is_suspected_sensitive(pack):
    r = review_bytes("참석자.hwpx", hwpx_bytes(["참석자 홍길동", "참석자 김철수"]), pack)
    assert r["grade"] == "S?" and r["finding_counts"] == {"PI-NAME": 2}
    assert {v["verdict"] for v in r["verdicts"]} == {"조건부"}
    f = r["findings"][0]
    assert f["rule_id"] == "PI-NAME" and f["certainty"] == "확인필요" and f["masked"] == "홍*동"
    assert any(b["ref"] == "pipa#제2조" for b in f["basis"])
    assert "홍길동" not in str(r)                           # 이력에 이름 원문이 남지 않는다


def test_many_names_trigger_aggregation_warning(pack):
    rows = [["성명"]] + [[f"김{chr(0xAC00 + i * 28)}수"] for i in range(1, 61)]
    r = review_bytes("명단.hwpx", hwpx_table_bytes(rows), pack)
    assert r["finding_counts"]["PI-NAME"] >= 50
    assert any("집합" in n for n in r["notes"])


def test_pack_validates_name_settings(pack_copy):
    import yaml

    from app.criteria.pack import CriteriaPack

    path = pack_copy / "names.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg["basis"] = [{"ref": "없는문서#제1조"}]
    cfg["surnames"] = ""
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    errors = CriteriaPack(pack_copy).validate()
    assert any("이름 탐지 설정" in e and "없는문서" in e for e in errors)
    assert any("성씨 목록이 비어 있음" in e for e in errors)

    path.unlink()                                           # 설정이 없으면 이름 탐지만 꺼진다
    pack = CriteriaPack(pack_copy)
    assert pack.names is None
    assert review_bytes("a.txt", "성명: 홍길동".encode(), pack)["finding_counts"] == {}


# ------------------------------------------------------------ 직무상 공개되는 이름
def _review(pack, text):
    from app.pipeline import review_bytes

    return review_bytes("a.txt", text.encode(), pack)


def test_public_office_names_are_reference_only(pack):
    r = _review(pack, "24.9이소영 의원, 25.4 윤준병 의원 발의 중\n장관 홍길동은 개회사를 하였다.")
    assert r["finding_counts"] == {"PUB-NAME": 3}
    assert r["grade"] == "O" and {v["verdict"] for v in r["verdicts"]} == {"가능"}
    f = r["findings"][0]
    assert f["grade"] is None and f["name"] == "직무상 공개되는 이름(공개 가능)" and f["masked"] == "이*영"
    assert "정보공개법 제9조제1항제6호 단서" in f["basis"][0]["detail"]


def test_ordinary_titles_are_not_treated_as_public(pack):
    r = _review(pack, "담당 차장 홍길동, 부장 김영수가 확인하였다.")
    assert r["finding_counts"] == {"PI-NAME": 2} and r["grade"] == "S?"


def test_public_name_with_identifier_is_not_exempt(pack):
    r = _review(pack, "홍길동 의원 010-1234-5678")
    assert "PUB-NAME" not in r["finding_counts"] and r["finding_counts"]["PI-NAME"] == 1
    assert r["grade"] in ("S", "S?")


def test_public_names_do_not_count_toward_aggregation(pack):
    names = ["김민수", "이영희", "박준호", "최지훈", "정수진", "강현우"]
    text = "\n".join(f"{names[i % 6]} 의원 {i}차 발의" for i in range(60))
    r = _review(pack, text)
    assert r["grade"] == "O" and not any("집합" in n for n in r["notes"])


def test_role_words_are_not_names(pack):
    r = _review(pack, "성명: 장관\n성명: 시장")
    assert r["finding_counts"] == {}


def test_public_setting_requires_basis(pack_copy):
    import yaml

    from app.criteria.pack import CriteriaPack

    path = pack_copy / "names.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg["public"]["basis"] = []
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    assert any("직무상 공개 이름 설정: 근거" in e for e in CriteriaPack(pack_copy).validate())
