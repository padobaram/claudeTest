import io
import struct
import zipfile
from pathlib import Path

import pytest

from app.extractors import extract_bytes, sniff
from app.extractors.hwp import HWPTAG_PARA_TEXT, iter_records, parse_para_text
from tests.python.conftest import hwpx_bytes, pdf_bytes


def texts(result, part=None):
    return [s.text for s in result.segments if part is None or s.part == part]


def test_sniff_ignores_extension():
    assert sniff(pdf_bytes(["hello"])) == "pdf"
    assert sniff(hwpx_bytes(["가"])) == "hwpx"
    assert sniff("평범한 글".encode("utf-8")) == "text"
    assert sniff(b"\x89PNG\r\n\x1a\n\x00\x00") == "png"
    assert sniff(bytes(range(256)) * 4) == "unknown"


def test_hwpx_body_table_header_metadata():
    r = extract_bytes("a.hwpx", hwpx_bytes(["첫 문단", "둘째 문단"], header="대외비", creator="홍길동"))
    assert r.status == "ok" and r.format == "hwpx"
    assert texts(r, "body") == ["첫 문단", "둘째 문단", "표 안의 글"]   # 표 글자는 한 번만
    assert texts(r, "header") == ["대외비"]
    assert texts(r, "metadata") == ["홍길동"]
    assert r.segments[1].location == "구역 1 문단 2" or "문단" in r.segments[1].location


def test_pdf_text_and_scanned_detection():
    long_text = "This page has enough characters to count as a text page."
    r = extract_bytes("a.pdf", pdf_bytes([long_text + "\ncontact: gildong@example.org"]))
    assert r.status == "ok" and "gildong@example.org" in r.segments[0].text
    assert r.segments[0].location == "1쪽"

    mixed = extract_bytes("b.pdf", pdf_bytes([long_text, ""]))
    assert mixed.status == "partial" and "2쪽 중 1쪽" in mixed.reason

    blank = extract_bytes("c.pdf", pdf_bytes(["", ""]))
    assert blank.status == "failed" and "스캔본" in blank.reason


def test_pdf_encrypted():
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(pdf_bytes(["secret text " * 5]))))
    writer.encrypt("pw")
    buf = io.BytesIO()
    writer.write(buf)
    r = extract_bytes("enc.pdf", buf.getvalue())
    assert r.status == "failed" and "암호" in r.reason


def test_docx_paragraph_table_header_comment_tracked_change():
    import docx

    d = docx.Document()
    d.add_paragraph("본문 문단")
    table = d.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "성명", "홍길동"
    d.sections[0].header.paragraphs[0].text = "머리말 글"
    d.core_properties.author = "작성자A"
    buf = io.BytesIO()
    d.save(buf)
    # 삭제된 글(변경내용 추적)을 직접 넣는다
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for item in src.infolist():
            data = src.read(item)
            if item.filename == "word/document.xml":
                data = data.replace(b"</w:body>", (
                    '<w:p><w:del w:id="1" w:author="a"><w:r><w:delText>지운 비밀</w:delText>'
                    '</w:r></w:del></w:p></w:body>').encode("utf-8"))
            z.writestr(item, data)
    r = extract_bytes("a.docx", out.getvalue())
    assert r.format == "docx" and r.status == "ok"
    assert "본문 문단" in texts(r, "body") and "성명 | 홍길동" in texts(r, "body")
    assert texts(r, "header") == ["머리말 글"]
    assert texts(r, "hidden") == ["지운 비밀"]
    assert "작성자A" in texts(r, "metadata")


def test_xlsx_rows_hidden_sheet_and_comment():
    import openpyxl
    from openpyxl.comments import Comment

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "명단"
    ws.append(["성명", "연락처"])
    ws.append(["홍길동", "010-1234-5678"])
    ws["B2"].comment = Comment("메모 내용", "작성자")
    hidden = wb.create_sheet("원자료")
    hidden.append(["숨긴 값"])
    hidden.sheet_state = "hidden"
    buf = io.BytesIO()
    wb.save(buf)
    r = extract_bytes("a.xlsx", buf.getvalue())
    assert r.format == "xlsx"
    assert "홍길동 | 010-1234-5678" in texts(r, "body")
    assert texts(r, "hidden") == ["숨긴 값"]
    assert texts(r, "comment") == ["메모 내용"]
    assert any(s.location == "시트 '명단' 2행" for s in r.segments)


def test_pptx_slide_notes_hidden():
    from pptx import Presentation

    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[5])
    s1.shapes.title.text = "보이는 제목"
    s1.notes_slide.notes_text_frame.text = "발표자 노트"
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "숨긴 슬라이드"
    s2._element.set("show", "0")
    buf = io.BytesIO()
    prs.save(buf)
    r = extract_bytes("a.pptx", buf.getvalue())
    assert texts(r, "body") == ["보이는 제목"]
    assert texts(r, "comment") == ["발표자 노트"]
    assert texts(r, "hidden") == ["숨긴 슬라이드"]


@pytest.mark.parametrize("encoding", ["utf-8", "cp949", "utf-16"])
def test_text_encodings(encoding):
    r = extract_bytes("a.txt", "첫 줄\n둘째 줄 가나다".encode(encoding))
    assert r.format == "text" and "둘째 줄 가나다" in r.segments[0].text


def test_zip_recurses_and_restores_korean_names():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("메모.txt", "안녕하세요")
        z.writestr("sub/a.hwpx", hwpx_bytes(["한글 문서"]))
        z.writestr("img.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
    r = extract_bytes("묶음.zip", buf.getvalue())
    assert r.format == "zip" and r.status == "partial"     # 이미지는 읽지 못함
    by_name = {c.name: c for c in r.children}
    assert by_name["메모.txt"].segments[0].text == "안녕하세요"
    assert by_name["sub/a.hwpx"].format == "hwpx"
    assert by_name["img.png"].status == "failed"


def test_zip_depth_limit():
    data = b"inner text"
    for i in range(5):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(f"level{i}.bin", data)
        data = buf.getvalue()
    r = extract_bytes("nested.zip", data)

    def deepest(x):
        return deepest(x.children[0]) if x.children else x

    assert deepest(r).status == "failed" and "중첩" in deepest(r).reason


def test_corrupt_file_does_not_raise():
    r = extract_bytes("broken.pdf", b"%PDF-1.7 garbage")
    assert r.status == "failed"


def test_image_and_unknown_are_undecidable():
    assert extract_bytes("a.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 10).status == "failed"
    assert "DRM" in extract_bytes("a.bin", bytes(range(256)) * 4).reason


# ----------------------------------------------------------------- HWP(바이너리)
def test_hwp_para_text_controls():
    def w(*codes):
        return b"".join(struct.pack("<H", c) for c in codes)

    payload = (w(ord("가"), ord("나")) + w(9) + b"\x00" * 14      # 탭(8글자 차지)
               + w(ord("A")) + w(11) + b"\x00" * 14               # 표·그림 자리(건너뜀)
               + w(ord("B"), 13))
    assert parse_para_text(payload) == "가나\tAB\n"


def test_hwp_record_iteration_with_extended_size():
    small = struct.pack("<I", HWPTAG_PARA_TEXT | (4 << 20)) + "가나".encode("utf-16-le")
    big_body = "다".encode("utf-16-le") * 3000
    big = struct.pack("<I", HWPTAG_PARA_TEXT | (0xFFF << 20)) + struct.pack("<I", len(big_body)) + big_body
    records = list(iter_records(small + big))
    assert [t for t, _ in records] == [HWPTAG_PARA_TEXT, HWPTAG_PARA_TEXT]
    assert parse_para_text(records[0][1]) == "가나" and len(records[1][1]) == 6000


def test_hwp_real_sample_if_available():
    samples = list(Path("/root/.claude/skills").rglob("*.hwp")) if Path("/root/.claude/skills").exists() else []
    if not samples:
        pytest.skip("시험용 HWP 표본 없음")
    r = extract_bytes(samples[0].name, samples[0].read_bytes())
    assert r.format == "hwp" and r.status == "ok" and r.char_count() > 50
    assert any("가" <= ch <= "힣" for s in r.segments for ch in s.text)   # 한글이 읽힘


def test_hwpx_equation_footnote_and_image_notice():
    """통합 시험에서 발견: 수식·각주·그림이 있는 문서."""
    import io
    import zipfile

    from app.extractors import extract_bytes

    ns = ('xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
          'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"')
    body = ("<hp:p><hp:run><hp:t>배출계수 =</hp:t></hp:run><hp:run><hp:equation>"
            "<hp:shapeComment>수식입니다.</hp:shapeComment><hp:script>{배출량} over {총발전량}</hp:script>"
            "</hp:equation></hp:run></hp:p>"
            "<hp:p><hp:run><hp:t>본문</hp:t><hp:ctrl><hp:footNote><hp:subList><hp:p><hp:run>"
            "<hp:t>각주 내용</hp:t></hp:run></hp:p></hp:subList></hp:footNote></hp:ctrl></hp:run></hp:p>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/section0.xml", f'<?xml version="1.0"?><hs:sec {ns}>{body}</hs:sec>')
        z.writestr("BinData/image1.JPG", b"\xff\xd8\xff")
        z.writestr("Preview/PrvImage.png", b"\x89PNG")              # 미리보기는 본문 그림이 아니다
    r = extract_bytes("수식.hwpx", buf.getvalue())
    by_loc = {s.location: s for s in r.segments}
    assert by_loc["구역 1 문단 1 수식"].text == "{배출량} over {총발전량}"
    assert "수식입니다." not in " ".join(s.text for s in r.segments)
    assert by_loc["구역 1 문단 3 (각주)"].text == "각주 내용" and by_loc["구역 1 문단 3 (각주)"].part == "comment"
    assert r.status == "ok" and len(r.warnings) == 1 and "그림 1개" in r.warnings[0]
