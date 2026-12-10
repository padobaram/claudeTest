"""화면 시험. 실제 창을 띄우지 않고(offscreen) 위젯 상태를 확인한다."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl          # noqa: E402
from PySide6.QtGui import QDropEvent                            # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox         # noqa: E402

from app.audit.store import AuditStore                          # noqa: E402
from app.criteria.pack import CriteriaPack                      # noqa: E402
from app.pipeline import review_bytes                           # noqa: E402
from app.ui import viewmodel as vm                              # noqa: E402
from app.ui.main_window import MainWindow                       # noqa: E402
from tests.python.conftest import hwpx_bytes, make_rrn          # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, pack, tmp_path):
    w = MainWindow(pack, tmp_path / "h.db")
    yield w
    w.close()


def wait_for_worker(view, qapp):
    assert view.worker is not None
    assert view.worker.wait(20_000)
    qapp.processEvents()
    qapp.processEvents()


def column(table, col):
    return [table.item(r, col).text() for r in range(table.rowCount())]


# ------------------------------------------------------------ 화면 없는 변환 로직
def test_viewmodel_rows(pack):
    rrn = make_rrn()
    review = review_bytes("명단.hwpx", hwpx_bytes([f"번호 {rrn}"], header="머리말 010-1234-5678"), pack)
    findings = vm.finding_rows(review, pack)
    assert all(len(row) == len(vm.FINDING_HEADERS) for row in findings)
    rrn_row = next(r for r in findings if r[1].startswith("주민등록번호"))
    assert rrn_row[2] == "S" and rrn not in rrn_row[4] and "개인정보 보호법 제24조의2" in rrn_row[6]
    assert any("[머리말·꼬리말]" in r[5] for r in findings)
    verdicts = vm.verdict_rows(review, pack)
    assert [v[1] for v in verdicts] == ["불가", "불가", "조건부", "조건부"]
    row = vm.history_row(review)
    assert row[1] == "명단.hwpx" and row[3] == "불가" and len(row) == len(vm.HISTORY_HEADERS)
    assert any(n.startswith("[기준]") for n in vm.notice_lines(review))


def test_document_rows_show_build_state(pack):
    rows = vm.document_rows(pack)
    assert len(rows) == len(pack.documents)
    law = next(r for r in rows if r[0] == "개인정보 보호법")
    assert law[3] == "시행예정" and law[4] == "2027-03-09"


# ------------------------------------------------------------ 검토 화면
def test_review_flow_shows_result_and_saves_history(window, qapp, tmp_path):
    rrn = make_rrn()
    doc = tmp_path / "명단.hwpx"
    doc.write_bytes(hwpx_bytes([f"신청인 {rrn}"]))
    clean = tmp_path / "공지.txt"
    clean.write_text("행사 안내문입니다.", encoding="utf-8")

    view = window.review
    view.start([doc, clean])
    wait_for_worker(view, qapp)

    assert view.files.count() == 2 and "2개 파일 검토 완료" in view.status.text()
    labels = [view.files.item(i).text() for i in range(view.files.count())]
    assert "[외부 공개 불가] 명단.hwpx" in labels and "[외부 공개 가능] 공지.txt" in labels

    view.files.setCurrentRow(labels.index("[외부 공개 불가] 명단.hwpx"))
    result = view.result
    assert result.title.text() == "명단.hwpx" and "민감(S) 추정" in result.grade.text()
    assert column(result.verdicts, 1) == ["불가", "불가", "조건부", "조건부"]
    assert any("주민등록번호" in t for t in column(result.findings, 1))
    assert rrn not in " ".join(column(result.findings, 4))          # 화면에도 원문이 나오지 않는다
    assert view.save_report.isEnabled()

    # 이력 화면이 자동으로 갱신된다
    assert window.history.table.rowCount() == 2


def test_folder_is_expanded_and_unreadable_file_is_undecidable(window, qapp, tmp_path):
    folder = tmp_path / "자료"
    (folder / "하위").mkdir(parents=True)
    (folder / "a.txt").write_text("내용", encoding="utf-8")
    (folder / "하위" / "스캔.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)
    window.review.start([folder])
    wait_for_worker(window.review, qapp)
    labels = [window.review.files.item(i).text() for i in range(window.review.files.count())]
    assert sorted(labels) == ["[외부 공개 가능] a.txt", "[판정 불가] 스캔.png"]
    window.review.files.setCurrentRow(labels.index("[판정 불가] 스캔.png"))
    assert set(column(window.review.result.verdicts, 1)) == {"판정불가"}


def test_drop_event_starts_review(window, qapp, tmp_path):
    doc = tmp_path / "끌어놓기.txt"
    doc.write_text("서버 10.20.30.40", encoding="utf-8")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(doc))])
    event = QDropEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    window.review.drop.dropEvent(event)
    wait_for_worker(window.review, qapp)
    assert window.review.files.item(0).text() == "[외부 공개 불가] 끌어놓기.txt"


def test_empty_selection_reports_nothing_to_review(window, tmp_path):
    window.review.start([tmp_path / "없는파일.txt"])
    assert window.review.worker is None and "검토할 파일이 없습니다" in window.review.status.text()


def test_report_file_contains_basis_but_not_original(window, qapp, tmp_path):
    rrn = make_rrn()
    doc = tmp_path / "명단.txt"
    doc.write_text(f"번호 {rrn}", encoding="utf-8")
    window.review.start([doc])
    wait_for_worker(window.review, qapp)
    out = tmp_path / "결과서.txt"
    window.review.write_report(window.review.result.review, out)
    text = out.read_text(encoding="utf-8")
    assert "개인정보 보호법 제24조의2" in text and "담당자의 확인이 필요" in text and rrn not in text


# ------------------------------------------------------------ 이력 화면
def test_history_search_select_and_verify(qapp, pack, tmp_path, monkeypatch):
    db = tmp_path / "h.db"
    store = AuditStore(db)
    review_bytes("예산보고.txt", "예산 집행 내역".encode(), pack, store=store)
    review_bytes("서버목록.txt", "서버 10.1.1.1".encode(), pack, store=store)
    store.close()
    window = MainWindow(pack, db)
    history = window.history
    assert history.table.rowCount() == 2 and history.count.text() == "2건"

    history.name.setText("서버")
    history.refresh()
    assert column(history.table, 1) == ["서버목록.txt"]
    history.table.selectRow(0)
    assert history.result.title.text() == "서버목록.txt"
    assert "10.1.***.***" in column(history.result.findings, 4)

    history.name.setText("")
    history.since.setText("2999-01-01")
    history.refresh()
    assert history.table.rowCount() == 0

    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: shown.append("ok"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append("warn"))
    assert history.verify() == [] and shown == ["ok"]
    window.close()


# ------------------------------------------------------------ 기준 화면
def test_criteria_view_lists_documents_and_rules(window, pack):
    view = window.criteria
    assert view.documents.rowCount() == len(pack.documents)
    assert view.rules.rowCount() == len(pack.rules) + 2 + len(pack.context["topics"])   # 이름 탐지·직무상 공개 이름 + 문맥 주제
    assert "PI-NAME" in column(view.rules, 0)
    assert "기준팩 검사: 통과" in view.state.text()
    assert "PI-RRN" in column(view.rules, 0)


def test_criteria_build_from_folder_updates_views(qapp, pack_copy, tmp_path):
    import yaml

    manifest = yaml.safe_load((pack_copy / "manifest.yaml").read_text(encoding="utf-8"))
    for d in manifest["documents"]:
        d["usage"] = "판별기준" if d["id"] == "keco-cyber" else d["usage"]
    src = tmp_path / "src"
    src.mkdir()
    keco = next(d for d in manifest["documents"] if d["id"] == "keco-cyber")
    (src / keco["source"]).write_bytes(hwpx_bytes(["제1조(목적) 시험용 조문이다.", "제2조(정의) 용어"]))

    window = MainWindow(CriteriaPack(pack_copy), tmp_path / "h.db")
    view = window.criteria
    assert "원문이 빌드되지 않았습니다" in view.state.text()
    changed = []
    view.pack_changed.connect(changed.append)
    view.build(src)
    assert view.worker.wait(20_000)
    qapp.processEvents()
    qapp.processEvents()
    assert changed and changed[0].built
    assert window.review.pack is changed[0]                      # 검토 화면이 새 기준을 쓴다
    row = next(r for r in range(view.documents.rowCount())
               if view.documents.item(r, 0).text().startswith("한국환경공단"))
    assert view.documents.item(row, 6).text() == "2"
    # 시험용 원문에는 제14조 등이 없으므로 검사 문제가 화면에 드러나야 한다
    assert "근거 조항 'keco-cyber#제14조'가 기준 문서에 없음" in view.state.text()
    window.close()


# ------------------------------------------------------------ 설정(문맥 판단)
def test_settings_tab_saves_and_updates_mode(qapp, pack, tmp_path):
    from app.settings import Settings

    path = tmp_path / "settings.json"
    w = MainWindow(pack, tmp_path / "h.db", Settings(), path)
    try:
        assert "기본 모드" in w.mode.text()
        view = w.settings_view
        view.enabled.setChecked(True)
        assert not view.save() and "모델 파일을 지정" in view.message.text()   # 모델 없이 켤 수 없다
        assert not path.exists()
        view.model.setText(str(tmp_path / "없는.gguf"))
        assert not view.save() and "없습니다" in view.message.text()
        model = tmp_path / "m.gguf"
        model.write_bytes(b"GGUF")
        view.model.setText(str(model))
        view.mode.setCurrentIndex(view.mode.findData("정밀"))
        assert view.save()
        assert Settings.load(path) == Settings(llm_enabled=True, model_path=str(model), llm_mode="정밀")
        assert w.review.settings.llm_enabled and "언어모델 추가 검토(정밀, m.gguf)" in w.mode.text()
    finally:
        w.close()


def test_review_continues_with_rules_when_model_cannot_load(qapp, pack, tmp_path):
    from app.settings import Settings

    bad = Settings(llm_enabled=True, model_path=str(tmp_path / "없는.gguf"))
    w = MainWindow(pack, tmp_path / "h.db", bad, tmp_path / "s.json")
    try:
        f = tmp_path / "a.hwpx"
        f.write_bytes(hwpx_bytes([f"신청인 {make_rrn()}"]))
        w.review.start([f])
        w.review.worker.wait(10_000)
        qapp.processEvents()
        (review,) = w.review.reviews.values()
        assert review["grade"] == "S" and review["mode"].startswith("기본 모드")
        assert "규칙만으로 검토" in w.review.status.text()
    finally:
        w.close()


def test_review_uses_context_detector_from_settings(qapp, pack, tmp_path, monkeypatch):
    import json

    from app.detectors.context import ContextDetector
    from app.ui import review_view

    class Fake:
        name = "fake"
        last_stats = {"seconds": 0.1}

        def generate(self, system, user, schema, max_tokens=300):
            no = next(int(line.split(".")[0]) for line in user.splitlines() if "확정되지 않은" in line)
            return json.dumps({"해당": [{"번호": no, "인용": "내부 검토 중", "이유": "미확정"}]}, ensure_ascii=False)

    monkeypatch.setattr(review_view, "build_context_detector",
                        lambda pack, settings: ContextDetector(pack.context, Fake()))
    w = MainWindow(pack, tmp_path / "h.db")
    try:
        f = tmp_path / "안.hwpx"
        f.write_bytes(hwpx_bytes(["조직개편(안)은 내부 검토 중이며 확정 전까지 공개를 금한다."]))
        w.review.start([f])
        w.review.worker.wait(10_000)
        qapp.processEvents()
        (review,) = w.review.reviews.values()
        assert review["grade"] == "S?" and "CTX-DECISION" in review["finding_counts"]
        assert "언어모델 판단" in w.review.result.findings.item(0, w.review.result.findings.columnCount() - 1).text() \
            or any("언어모델 판단" in (w.review.result.findings.item(0, c).text())
                   for c in range(w.review.result.findings.columnCount()))
    finally:
        w.close()


def test_criteria_view_lists_context_topics(window, pack):
    ids = {window.criteria.rules.item(r, 0).text() for r in range(window.criteria.rules.rowCount())}
    assert {"CTX-DECISION", "CTX-AUDIT"} <= ids
    assert "문맥 판단 주제 10개" in window.criteria.state.text()


def test_internal_notice_and_default_model_button(qapp, pack, tmp_path):
    from app.llm.models import default_model_path
    from app.settings import Settings

    path = tmp_path / "settings.json"
    w = MainWindow(pack, tmp_path / "h.db", Settings(), path)
    try:
        assert "사내 내부용" in w.internal_notice.text()
        view = w.settings_view
        assert "사내 내부용" in view.license_notice.text() and "Apache License 2.0" in view.license_notice.text()
        assert not view.apply_default() and "기본 모델 파일이 없습니다" in view.message.text()
        assert not path.exists()
        model = default_model_path()
        model.parent.mkdir(parents=True)
        model.write_bytes(b"GGUF")
        view.model.setText("예전 경로.gguf")
        assert view.apply_default()
        assert Settings.load(path) == Settings(llm_enabled=True, model_path="")
        assert "언어모델 추가 검토(선별, qwen2.5-1.5b-instruct-q4_k_m.gguf)" in w.mode.text()
    finally:
        w.close()


def test_simple_banner_first_and_details_on_demand(window, qapp, pack):
    result = window.review.result
    assert result.banner.isHidden() and result.toggle.isHidden()          # 검토 전에는 보이지 않는다
    result.show_review(review_bytes("명단.hwpx", hwpx_bytes([f"신청인 {make_rrn()}"]), pack))
    assert not result.banner.isHidden() and "외부 공개 불가" in result.banner.text()
    assert "주민등록번호" in result.simple.text() and "할 일" in result.simple.text()
    assert result.details.isHidden() and result.findings.rowCount() >= 1   # 근거는 채워 두되 접어 둔다
    result.toggle.click()
    assert not result.details.isHidden() and result.toggle.text() == "자세한 근거 숨기기"
    result.show_review(review_bytes("공지.txt", "행사를 개최합니다.".encode(), pack))
    assert "외부 공개 가능" in result.banner.text() and "#1b7f3b" in result.banner.styleSheet()
