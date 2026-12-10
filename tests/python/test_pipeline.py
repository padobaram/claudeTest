import io
import json
import socket
import zipfile

from app.audit.store import AuditStore
from app.cli import main
from app.pipeline import review_bytes
from app.report import render
from tests.python.conftest import PACK_DIR, hwpx_bytes, make_rrn, pdf_bytes


def verdicts(review):
    return {v["purpose"]: v["verdict"] for v in review["verdicts"]}


def test_clean_document_is_open(pack):
    r = review_bytes("공지.hwpx", hwpx_bytes(["2026년 환경의 날 행사를 안내합니다."]), pack)
    assert r["grade"] == "O" and set(verdicts(r).values()) == {"가능"}
    assert r["mode"].startswith("기본 모드") and r["criteria_version"] == "2026.12-01"
    assert len(r["file"]["sha256"]) == 64 and r["reviewed_at"][-6] in "+-"     # 시간대 포함


def test_personal_data_document(pack):
    rrn = make_rrn()
    r = review_bytes("명단.hwpx", hwpx_bytes([f"홍길동 {rrn}", "연락처 010-1234-5678"], creator="김작성"), pack)
    assert r["grade"] == "S" and verdicts(r)["publish"] == "불가"
    rules = {f["rule_id"] for f in r["findings"]}
    assert {"PI-RRN", "PI-MOBILE", "META-PERSON"} <= rules
    dumped = json.dumps(r, ensure_ascii=False)
    assert rrn not in dumped and "1234-5678" not in dumped          # 원문은 어디에도 남지 않는다
    assert "홍길동" not in dumped


def test_confidential_marking_in_header(pack):
    r = review_bytes("계획.hwpx", hwpx_bytes(["사업 계획"], header="대 외 비"), pack)
    assert r["grade"] == "C" and set(verdicts(r).values()) == {"불가"}
    assert r["findings"][0]["part"] == "header"


def test_archive_members_reviewed_individually(pack):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("공지.txt", "행사 안내")
        z.writestr("서버.txt", "DB 서버 10.20.30.40")
        z.writestr("스캔.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
    r = review_bytes("자료.zip", buf.getvalue(), pack)
    assert r["grade"] == "S"
    assert [m["name"] for m in r["members"]] == ["공지.txt", "서버.txt", "스캔.png"]
    assert r["findings"][0]["member"] == "서버.txt"
    assert any("검토하지 못함" in n for n in r["notes"])


def test_unreadable_file(pack):
    r = review_bytes("스캔.pdf", pdf_bytes([""]), pack)
    assert r["grade"] is None and set(verdicts(r).values()) == {"판정불가"}


def test_review_is_recorded_and_reproducible(pack, tmp_path):
    store = AuditStore(tmp_path / "h.db")
    data = hwpx_bytes([f"번호 {make_rrn()}"])
    r1 = review_bytes("a.hwpx", data, pack, store=store)
    r2 = review_bytes("a.hwpx", data, pack, store=store)
    assert store.verify() == [] and len(store.search(name="a.hwpx")) == 2
    assert r1["findings"] == r2["findings"] and r1["verdicts"] == r2["verdicts"]   # 재현성
    saved = store.get(r1["review_id"])
    assert saved["file"]["sha256"] == r1["file"]["sha256"]


def test_report_shows_basis_and_disclaimer(pack):
    r = review_bytes("명단.hwpx", hwpx_bytes([f"번호 {make_rrn()}"]), pack)
    text = render(r, pack)
    assert "개인정보 보호법 제24조의2" in text
    assert "한국환경공단 사이버보안 업무지침 개정(안) 제71조" in text
    assert "담당자의 확인이 필요" in text and "2027-03-09 시행 예정" in text


def test_first_review_never_touches_network(pack, monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("1차 검토 중 네트워크 연결 시도")

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    r = review_bytes("a.pdf", pdf_bytes(["server 10.1.2.3 and mail gildong@example.org, more text here"]), pack)
    assert r["grade"] == "S"


def test_cli_review_history_verify(tmp_path, capsys):
    doc = tmp_path / "서버목록.txt"
    doc.write_text("운영 서버 192.168.10.5\n", encoding="utf-8")
    db = str(tmp_path / "h.db")
    assert main(["review", str(doc), "--db", db, "--pack", str(PACK_DIR)]) == 0
    out = capsys.readouterr().out
    assert "192.168.***.***" in out and "민감(S) 추정" in out and "192.168.10.5" not in out
    assert main(["history", "--db", db]) == 0
    assert "서버목록.txt" in capsys.readouterr().out
    assert main(["history", "--db", db, "--verify"]) == 0
    assert "이상 없음" in capsys.readouterr().out
    assert main(["criteria", "validate", "--pack", str(PACK_DIR)]) == 0
