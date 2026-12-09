"""이력 화면: 판별 이력을 찾아보고 무결성을 확인한다."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSplitter, QVBoxLayout, QWidget)
from PySide6.QtCore import Qt

from app.audit.store import AuditStore
from app.criteria.pack import CriteriaPack
from app.ui import viewmodel as vm
from app.ui.widgets import ResultWidget, fill_table, make_table


class HistoryView(QWidget):
    def __init__(self, pack: CriteriaPack, db_path: Path, parent=None):
        super().__init__(parent)
        self.pack = pack
        self.store = AuditStore(db_path)
        self.rows: list[dict] = []

        self.name = QLineEdit()
        self.name.setPlaceholderText("파일명")
        self.since = QLineEdit()
        self.since.setPlaceholderText("시작일 (예: 2026-12-01)")
        self.until = QLineEdit()
        self.until.setPlaceholderText("종료일 (예: 2026-12-31)")
        self.search_button = QPushButton("찾기")
        self.verify_button = QPushButton("이력 무결성 확인")
        self.count = QLabel("")
        self.table = make_table(vm.HISTORY_HEADERS, stretch_col=1)
        self.result = ResultWidget(pack)

        for edit in (self.name, self.since, self.until):
            edit.returnPressed.connect(self.refresh)
        self.search_button.clicked.connect(self.refresh)
        self.verify_button.clicked.connect(self.verify)
        self.table.itemSelectionChanged.connect(self._select)

        bar = QHBoxLayout()
        bar.addWidget(self.name, 2)
        bar.addWidget(self.since, 1)
        bar.addWidget(self.until, 1)
        bar.addWidget(self.search_button)
        bar.addWidget(self.verify_button)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.result)
        split.setSizes([260, 460])
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.count)
        layout.addWidget(split, 1)
        self.refresh()

    def refresh(self) -> None:
        until = self.until.text().strip()
        self.rows = self.store.search(
            name=self.name.text().strip() or None,
            since=self.since.text().strip() or None,
            until=f"{until}T99" if until else None,    # 종료일 당일 기록까지 포함
            limit=500)
        fill_table(self.table, [vm.history_row(r) for r in self.rows], (3, 4, 5, 6), vm.VERDICT_COLORS)
        self.count.setText(f"{len(self.rows)}건" + (" (최근 500건까지 표시)" if len(self.rows) == 500 else ""))
        self.result.clear()

    def _select(self) -> None:
        row = self.table.currentRow()
        if 0 <= row < len(self.rows):
            self.result.show_review(self.rows[row])

    def verify(self) -> list[str]:
        problems = self.store.verify()
        if problems:
            QMessageBox.warning(self, "이력 무결성 확인",
                                "이력이 변경된 흔적이 있습니다.\n\n" + "\n".join(problems[:20]))
        else:
            QMessageBox.information(self, "이력 무결성 확인", "이상 없음: 기록이 변경되지 않았습니다.")
        return problems
