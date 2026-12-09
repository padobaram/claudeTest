"""기준 화면: 적용 중인 기준팩을 보여주고 원문을 빌드한다."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from app.criteria import builder
from app.criteria.pack import CriteriaPack
from app.ui import viewmodel as vm
from app.ui.widgets import fill_table, make_table

STATUS_COLORS = {"시행": "#1b7f3b", "시행예정": "#b26a00", "개정안": "#b26a00", "폐지": "#616161"}


class BuildWorker(QThread):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, pack_dir: Path, sources: Path, parent=None):
        super().__init__(parent)
        self.pack_dir, self.sources = pack_dir, sources

    def run(self) -> None:
        try:
            self.done.emit(builder.build(self.pack_dir, self.sources))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class CriteriaView(QWidget):
    pack_changed = Signal(object)

    def __init__(self, pack: CriteriaPack, parent=None):
        super().__init__(parent)
        self.pack = pack
        self.worker: BuildWorker | None = None

        self.header = QLabel("")
        self.header.setObjectName("resultTitle")
        self.state = QLabel("")
        self.state.setWordWrap(True)
        self.build_zip = QPushButton("기준 원문 압축파일로 빌드")
        self.build_dir = QPushButton("기준 원문 폴더로 빌드")
        self.build_zip.clicked.connect(self._pick_zip)
        self.build_dir.clicked.connect(self._pick_dir)
        self.documents = make_table(vm.DOCUMENT_HEADERS, stretch_col=7)
        self.rules = make_table(["규칙 ID", "분류", "탐지 항목", "등급", "근거"], stretch_col=4)

        buttons = QHBoxLayout()
        buttons.addWidget(self.build_zip)
        buttons.addWidget(self.build_dir)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addWidget(self.header)
        layout.addWidget(self.state)
        layout.addLayout(buttons)
        label = QLabel("기준 문서")
        label.setObjectName("sectionLabel")
        layout.addWidget(label)
        layout.addWidget(self.documents, 3)
        label = QLabel("탐지 규칙")
        label.setObjectName("sectionLabel")
        layout.addWidget(label)
        layout.addWidget(self.rules, 2)
        self.reload()

    def reload(self) -> None:
        pack = self.pack
        self.header.setText(f"기준팩 {pack.version}")
        errors = pack.validate()
        lines = [f"문서 {len(pack.documents)}개, 탐지 규칙 {len(pack.rules)}개, "
                 f"문맥 판단 주제 {len((pack.context or {}).get('topics', []))}개"]
        if pack.built:
            lines.append(f"원문 빌드: {pack.lock.get('built_at', '-')}")
        else:
            lines.append("원문이 빌드되지 않았습니다. 규칙의 근거 조항이 실제로 있는지 검사하려면 원문을 빌드하세요.")
        lines += [f"빌드 문제: {p}" for p in pack.lock.get("problems", [])]
        lines.append("기준팩 검사: 통과" if not errors else "기준팩 검사 문제:\n  " + "\n  ".join(errors))
        self.state.setText("\n".join(lines))
        fill_table(self.documents, vm.document_rows(pack), 3, STATUS_COLORS)
        rows = [[r.id, r.category, r.name, r.grade or "참고", vm.basis_text(pack, r.basis)]
                for r in pack.rules]
        if pack.names:
            n = pack.names
            rows.append([n.get("id", "PI-NAME"), n.get("category", "B"),
                         n.get("name", "사람 이름") + " - 성씨·문맥 기반(names.yaml)",
                         n.get("grade") or "참고", vm.basis_text(pack, n.get("basis") or [])])
        ctx = pack.context or {}
        rows += [[t["id"], t.get("category", ""), t["name"] + " - 언어모델 문맥 판단(context.yaml)",
                  f"{t.get('grade', ctx.get('grade', 'S'))}(확인필요)", vm.basis_text(pack, t.get("basis") or [])]
                 for t in ctx.get("topics", [])]
        fill_table(self.rules, rows)

    def _pick_zip(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "기준 원문 압축파일", "", "압축파일 (*.zip)")
        if name:
            self.build(Path(name))

    def _pick_dir(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "기준 원문 폴더")
        if name:
            self.build(Path(name))

    def build(self, sources: Path) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self.state.setText("기준 원문을 읽는 중입니다...")
        self.build_zip.setEnabled(False)
        self.build_dir.setEnabled(False)
        self.worker = BuildWorker(self.pack.root, sources, self)
        self.worker.done.connect(self._built)
        self.worker.failed.connect(lambda msg: self._finish(f"빌드 실패: {msg}"))
        self.worker.start()

    def _built(self, lock: dict) -> None:
        self.pack = CriteriaPack(self.pack.root)
        self._finish(None)
        self.pack_changed.emit(self.pack)

    def _finish(self, message: str | None) -> None:
        self.build_zip.setEnabled(True)
        self.build_dir.setEnabled(True)
        self.reload()
        if message:
            self.state.setText(message)
