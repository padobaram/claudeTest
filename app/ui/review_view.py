"""검토 화면: 파일을 끌어다 놓거나 골라서 검토한다."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QProgressBar,
                               QPushButton, QSplitter, QVBoxLayout, QWidget)

from app.audit.store import AuditStore
from app.criteria.pack import CriteriaPack
from app.llm.factory import build_context_detector
from app.pipeline import review_file
from app.report import render
from app.settings import Settings
from app.ui import viewmodel as vm
from app.ui.widgets import ResultWidget


class ReviewWorker(QThread):
    """화면이 멈추지 않도록 검토를 별도 스레드에서 돌린다."""
    reviewed = Signal(str, dict)
    failed = Signal(str, str)

    notice = Signal(str)

    def __init__(self, paths: list[Path], pack: CriteriaPack, db_path: Path, parent=None,
                 settings: Settings | None = None):
        super().__init__(parent)
        self.paths, self.pack, self.db_path = paths, pack, db_path
        self.settings = settings or Settings()

    def run(self) -> None:
        context = None
        try:                                   # 모델을 읽지 못해도 규칙 검토는 계속한다
            context = build_context_detector(self.pack, self.settings)
        except Exception as exc:
            self.notice.emit(f"문맥 판단을 쓸 수 없어 규칙만으로 검토합니다: {exc}")
        store = AuditStore(self.db_path)      # SQLite 연결은 쓰는 스레드에서 연다
        try:
            for path in self.paths:
                if self.isInterruptionRequested():
                    break
                try:
                    self.reviewed.emit(str(path), review_file(path, self.pack, store, context))
                except Exception as exc:       # 한 파일의 오류가 나머지 검토를 막지 않게 한다
                    self.failed.emit(str(path), f"{type(exc).__name__}: {exc}")
        finally:
            store.close()


class DropArea(QLabel):
    dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__("검토할 파일이나 폴더를 여기에 끌어다 놓으세요", parent)
        self.setObjectName("dropArea")
        self.setAlignment(Qt.AlignCenter)
        self.setAcceptDrops(True)
        self.setMinimumHeight(90)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.dropped.emit(paths)


def expand_paths(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.is_file())
        elif p.is_file():
            files.append(p)
    return files


class ReviewView(QWidget):
    review_saved = Signal()

    def __init__(self, pack: CriteriaPack, db_path: Path, parent=None, settings: Settings | None = None):
        super().__init__(parent)
        self.pack, self.db_path = pack, db_path
        self.settings = settings or Settings()
        self.notice = ""
        self.worker: ReviewWorker | None = None
        self.reviews: dict[str, dict] = {}
        self.done = self.total = 0

        self.drop = DropArea()
        self.drop.dropped.connect(self.start)
        self.pick_files = QPushButton("파일 선택")
        self.pick_folder = QPushButton("폴더 선택")
        self.save_report = QPushButton("결과서 저장")
        self.save_report.setEnabled(False)
        self.pick_files.clicked.connect(self._pick_files)
        self.pick_folder.clicked.connect(self._pick_folder)
        self.save_report.clicked.connect(self._save_report)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.status = QLabel("")
        self.files = QListWidget()
        self.files.currentItemChanged.connect(self._select)
        self.result = ResultWidget(pack)

        buttons = QHBoxLayout()
        for b in (self.pick_files, self.pick_folder, self.save_report):
            buttons.addWidget(b)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.drop)
        left_layout.addLayout(buttons)
        left_layout.addWidget(self.progress)
        left_layout.addWidget(self.status)
        left_layout.addWidget(QLabel("검토한 파일"))
        left_layout.addWidget(self.files, 1)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.result)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([320, 880])
        layout = QVBoxLayout(self)
        layout.addWidget(split)

    # ------------------------------------------------------------ 동작
    def _pick_files(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(self, "검토할 파일 선택")
        if names:
            self.start([Path(n) for n in names])

    def _pick_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "검토할 폴더 선택")
        if name:
            self.start([Path(name)])

    def start(self, paths: list[Path]) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.status.setText("검토가 진행 중입니다. 끝난 뒤 다시 시도하세요.")
            return
        files = expand_paths(paths)
        if not files:
            self.status.setText("검토할 파일이 없습니다.")
            return
        self.done, self.total = 0, len(files)
        self.progress.setRange(0, self.total)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.status.setText(f"{self.total}개 파일 검토 중...")
        self.notice = ""
        self.worker = ReviewWorker(files, self.pack, self.db_path, self, self.settings)
        self.worker.notice.connect(self._on_notice)
        self.worker.reviewed.connect(self._on_reviewed)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _add_item(self, key: str, label: str, color: str) -> QListWidgetItem:
        item = QListWidgetItem(label)
        item.setData(Qt.UserRole, key)
        item.setForeground(QBrush(QColor(color)))
        item.setToolTip(key)
        self.files.insertItem(0, item)
        return item

    def _on_reviewed(self, path: str, review: dict) -> None:
        key = review["review_id"]
        self.reviews[key] = review
        grade = review["grade"] or "판정불가"
        item = self._add_item(key, f"[{grade}] {review['file']['name']}",
                              vm.GRADE_COLORS.get(review["grade"], "#616161"))
        self.files.setCurrentItem(item)
        self._step()

    def _on_failed(self, path: str, message: str) -> None:
        self._add_item("", f"[오류] {Path(path).name}: {message}", "#616161")
        self._step()

    def _on_notice(self, message: str) -> None:
        self.notice = message
        self.status.setText(message)

    def _step(self) -> None:
        self.done += 1
        self.progress.setValue(self.done)

    def _on_finished(self) -> None:
        self.progress.setVisible(False)
        done = f"{self.done}개 파일 검토 완료. 이력에 저장했습니다."
        self.status.setText(f"{done}\n{self.notice}" if self.notice else done)
        self.review_saved.emit()

    def _select(self, item: QListWidgetItem | None) -> None:
        review = self.reviews.get(item.data(Qt.UserRole)) if item else None
        if review:
            self.result.show_review(review)
        self.save_report.setEnabled(review is not None)

    def _save_report(self) -> None:
        review = self.result.review
        if not review:
            return
        default = f"검토결과_{Path(review['file']['name']).stem}.txt"
        name, _ = QFileDialog.getSaveFileName(self, "결과서 저장", default, "텍스트 (*.txt)")
        if name:
            self.write_report(review, Path(name))
            QMessageBox.information(self, "결과서 저장", f"저장했습니다.\n{name}")

    def write_report(self, review: dict, path: Path) -> None:
        path.write_text(render(review, self.pack, max_findings=10_000), encoding="utf-8")
