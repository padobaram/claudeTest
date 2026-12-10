"""주 화면."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QMessageBox, QTabWidget, QVBoxLayout, QWidget

from app import __version__
from app.criteria.pack import CriteriaPack
from app.ui.criteria_view import CriteriaView
from app.ui.history_view import HistoryView
from app.notice import INTERNAL_NOTICE
from app.settings import Settings
from app.ui.review_view import ReviewView
from app.ui.settings_view import SettingsView

STYLE = """
QWidget { font-size: 10pt; }
#dropArea { border: 2px dashed #90a4ae; border-radius: 8px; color: #546e7a; background: #f5f7f8; padding: 12px; }
#resultTitle { font-size: 14pt; font-weight: bold; }
#gradeBadge { font-weight: bold; }
#sectionLabel { font-weight: bold; margin-top: 6px; }
#summary { color: #455a64; }
#notices { background: #fff8e1; border: 1px solid #ffe082; border-radius: 4px; padding: 6px; }
#disclaimer { color: #b71c1c; padding: 4px 0; }
QTableWidget { gridline-color: #e0e0e0; }
QHeaderView::section { background: #eceff1; padding: 4px; border: 0; border-right: 1px solid #cfd8dc; font-weight: bold; }
"""


class MainWindow(QMainWindow):
    def __init__(self, pack: CriteriaPack, db_path: Path, settings: Settings | None = None,
                 settings_path: Path | None = None):
        super().__init__()
        self.settings = settings or Settings()
        self.setWindowTitle(f"공개적합성 검토기 {__version__}")
        self.resize(1280, 820)
        self.review = ReviewView(pack, db_path, settings=self.settings)
        self.history = HistoryView(pack, db_path)
        self.criteria = CriteriaView(pack)
        self.settings_view = SettingsView(pack, self.settings, settings_path)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.review, "검토")
        self.tabs.addTab(self.history, "이력")
        self.tabs.addTab(self.criteria, "기준")
        self.tabs.addTab(self.settings_view, "설정")
        self.internal_notice = QLabel(INTERNAL_NOTICE)
        self.internal_notice.setObjectName("disclaimer")
        self.internal_notice.setWordWrap(True)
        central = QWidget()
        box = QVBoxLayout(central)
        box.setContentsMargins(6, 6, 6, 0)
        box.addWidget(self.tabs, 1)
        box.addWidget(self.internal_notice)
        self.setCentralWidget(central)
        self.mode = QLabel("")
        self.statusBar().addPermanentWidget(self.mode)
        self.review.review_saved.connect(self.history.refresh)
        self.criteria.pack_changed.connect(self._set_pack)
        self.settings_view.settings_changed.connect(self._set_settings)
        self._set_pack(pack)

    def _set_pack(self, pack: CriteriaPack) -> None:
        self.review.pack = self.review.result.pack = pack
        self.history.pack = self.history.result.pack = pack
        self.settings_view.pack = pack
        self.pack = pack
        self._show_mode()

    def _set_settings(self, settings: Settings) -> None:
        self.settings = self.review.settings = settings
        self._show_mode()

    def _show_mode(self) -> None:
        s = self.settings
        mode = (f"옵션 모드: 지침 + 언어모델 추가 검토({s.llm_mode}, {Path(s.resolved_model_path()).name or '모델 없음'})"
                if s.llm_enabled else "기본 모드: 지침 기반 검토")
        self.mode.setText(f"기준팩 {self.pack.version}  |  {mode}  |  인터넷 연결 사용 안 함")


def run(pack_dir: Path | None = None, db_path: Path | None = None) -> int:
    from app.cli import default_db, load_pack

    app = QApplication.instance() or QApplication(sys.argv)
    if sys.platform == "win32":
        app.setFont(QFont("맑은 고딕", 10))
    app.setStyleSheet(STYLE)
    pack = load_pack(str(pack_dir) if pack_dir else None)
    errors = pack.validate()
    if errors:
        QMessageBox.critical(None, "기준팩 오류",
                             "기준팩에 문제가 있어 시작할 수 없습니다.\n\n" + "\n".join(errors[:20]))
        return 2
    window = MainWindow(pack, db_path or default_db(), Settings.load())
    window.show()
    return app.exec()
