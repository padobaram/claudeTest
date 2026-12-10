"""여러 화면에서 함께 쓰는 위젯."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHeaderView, QLabel, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from app.criteria.pack import CriteriaPack
from html import escape

from app.report import DISCLAIMER
from app.simple import simplify
from app.ui import viewmodel as vm


def make_table(headers: list[str], stretch_col: int | None = None) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setAlternatingRowColors(True)
    table.setWordWrap(True)
    table.verticalHeader().setVisible(False)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    header.setStretchLastSection(stretch_col is None)
    if stretch_col is not None:
        header.setSectionResizeMode(stretch_col, QHeaderView.Stretch)
    return table


def fill_table(table: QTableWidget, rows: list[list[str]], color_col: int | tuple | None = None,
               colors: dict | None = None) -> None:
    color_cols = color_col if isinstance(color_col, tuple) else (color_col,)
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            if c in color_cols and colors and value in colors:
                item.setForeground(QBrush(QColor(colors[value])))
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            table.setItem(r, c, item)
    table.resizeRowsToContents()


class ResultWidget(QWidget):
    """검토 결과 한 건을 보여준다. 검토 화면과 이력 화면이 함께 쓴다."""

    def __init__(self, pack: CriteriaPack, parent=None):
        super().__init__(parent)
        self.pack = pack
        self.review: dict | None = None

        self.title = QLabel("검토 결과가 여기에 표시됩니다.")
        self.title.setObjectName("resultTitle")
        self.title.setWordWrap(True)
        self.banner = QLabel("")                      # 한눈에 보기: 큰 글씨의 결론
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        self.simple = QLabel("")                      # 목적별 결과, 이유, 할 일
        self.simple.setObjectName("simple")
        self.simple.setWordWrap(True)
        self.simple.setTextFormat(Qt.RichText)
        self.simple.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.toggle = QPushButton("자세한 근거 보기")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self.set_details_visible)
        self.details = QWidget()
        self.grade = QLabel("")
        self.grade.setObjectName("gradeBadge")
        self.summary = QLabel("")
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.summary.setObjectName("summary")
        self.verdicts = make_table(vm.VERDICT_HEADERS, stretch_col=2)
        self.verdicts.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.notices = QLabel("")
        self.notices.setWordWrap(True)
        self.notices.setObjectName("notices")
        self.findings_label = QLabel("탐지 항목")
        self.findings_label.setObjectName("sectionLabel")
        self.findings = make_table(vm.FINDING_HEADERS, stretch_col=6)
        self.disclaimer = QLabel(DISCLAIMER)
        self.disclaimer.setWordWrap(True)
        self.disclaimer.setObjectName("disclaimer")

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        label = QLabel("활용 목적별 판정")
        label.setObjectName("sectionLabel")
        detail = QVBoxLayout(self.details)
        detail.setContentsMargins(0, 0, 0, 0)
        detail.addWidget(line)
        detail.addWidget(self.grade, 0, Qt.AlignLeft)
        detail.addWidget(self.summary)
        detail.addWidget(label)
        detail.addWidget(self.verdicts)
        detail.addWidget(self.notices)
        detail.addWidget(self.findings_label)
        detail.addWidget(self.findings, 1)
        self.findings.setMinimumHeight(140)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.addWidget(self.title)
        layout.addWidget(self.banner)
        layout.addWidget(self.simple)
        layout.addWidget(self.toggle, 0, Qt.AlignLeft)
        layout.addWidget(self.details, 1)
        layout.addStretch(0)
        layout.addWidget(self.disclaimer)
        self.details.setVisible(False)
        self.clear()

    def clear(self) -> None:
        self.review = None
        self.title.setText("검토 결과가 여기에 표시됩니다.")
        self.banner.setVisible(False)
        self.simple.setVisible(False)
        self.toggle.setVisible(False)
        self.grade.setVisible(False)
        self.summary.setText("")
        self.notices.setVisible(False)
        fill_table(self.verdicts, [])
        self._fit_verdicts()
        fill_table(self.findings, [])
        self.findings_label.setText("탐지 항목")

    def set_details_visible(self, on: bool) -> None:
        self.details.setVisible(on)
        self.simple.setVisible(not on and self.review is not None)   # 좁은 화면에서 겹치지 않게 번갈아 보인다
        self.toggle.setText("자세한 근거 숨기기" if on else "자세한 근거 보기")
        if on:
            self.verdicts.resizeRowsToContents()
            self._fit_verdicts()

    def _show_simple(self, review: dict) -> None:
        s = simplify(review)
        self.banner.setText(f"{s['mark']}  {s['headline']}")
        self.banner.setStyleSheet(f"background:{s['color']}; color:white; font-size:20pt; font-weight:bold; "
                                  "padding:14px 18px; border-radius:8px;")
        parts = [f"<p style='font-size:11pt'>{escape(s['detail'])}</p>", "<table cellspacing='6'>"]
        for p in s["purposes"]:
            parts.append(f"<tr><td style='color:{p['color']}; font-weight:bold'>{p['mark']}</td>"
                         f"<td>{escape(p['name'])}</td>"
                         f"<td style='color:{p['color']}; font-weight:bold'>{p['verdict']}</td></tr>")
        parts.append("</table>")
        if s["reasons"]:
            parts.append("<p><b>이유</b></p><ul>" + "".join(f"<li>{escape(r)}</li>" for r in s["reasons"]))
            if s["more"]:
                parts.append(f"<li>그 밖에 {s['more']}건(자세한 근거 참고)</li>")
            parts.append("</ul>")
        parts.append(f"<p><b>할 일</b>: {escape(s['action'])}</p>")
        self.simple.setText("".join(parts))
        self.banner.setVisible(True)
        self.toggle.setVisible(True)
        self.simple.setVisible(not self.toggle.isChecked())

    def _fit_verdicts(self) -> None:
        """목적별 판정 표는 스크롤 없이 네 줄이 모두 보이게 높이를 맞춘다."""
        t = self.verdicts
        height = t.horizontalHeader().height() + 2 * t.frameWidth()
        height += sum(t.rowHeight(r) for r in range(t.rowCount()))
        t.setFixedHeight(max(height, 60))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.verdicts.resizeRowsToContents()
        self._fit_verdicts()

    def show_review(self, review: dict) -> None:
        self.review = review
        self.title.setText(review["file"]["name"])
        self._show_simple(review)
        color = vm.GRADE_COLORS.get(review["grade"], "#616161")
        self.grade.setText(f"추정 등급: {review['grade_name']}")
        self.grade.setStyleSheet(f"background:{color}; color:white; padding:4px 10px; border-radius:4px;")
        self.grade.setVisible(True)
        self.summary.setText("\n".join(vm.summary_lines(review)))
        fill_table(self.verdicts, vm.verdict_rows(review, self.pack), 1, vm.VERDICT_COLORS)
        self._fit_verdicts()
        notices = vm.notice_lines(review)
        self.notices.setText("\n".join(f"• {n}" for n in notices))
        self.notices.setVisible(bool(notices))
        rows = vm.finding_rows(review, self.pack)
        fill_table(self.findings, rows)
        self.findings_label.setText(f"탐지 항목 ({len(rows)}건)")
