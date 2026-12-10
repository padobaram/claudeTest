"""설정 화면: 문맥 판단(로컬 언어모델) 사용 여부와 모델 파일."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from app.criteria.pack import CriteriaPack
from app.llm.models import DEFAULT_MODEL, default_model_path
from app.notice import INTERNAL_NOTICE, MODEL_NOTICE
from app.settings import Settings

GUIDE = (
    "기본 모드는 프로그램에 저장된 지침·법령 기준(기준팩)으로 검토합니다.\n"
    "옵션 모드는 여기에 더해, 규칙으로 잡기 어려운 내용을 PC 안의 언어모델로 한 번 더 살핍니다.\n"
    "· 모델은 이 PC에서만 실행되며, 문서 내용을 외부로 보내지 않습니다.\n"
    "· 언어모델의 판단은 항상 '확인필요'로 표시되고, 규칙이 찾은 결과를 지우거나 낮추지 못합니다.\n"
    "· 언어모델은 틀릴 수 있습니다. 놓치는 내용도, 잘못 짚는 내용도 있으므로 최종 판단은 담당자가 합니다.\n"
    "· 기본 모델은 Qwen2.5-1.5B-Instruct 입니다. 모델 파일(1.1GB)은 프로그램에 들어 있지 않으므로 "
    "기본 위치에 두거나 직접 지정하세요."
)


class BenchWorker(QThread):
    finished_text = Signal(str)

    def __init__(self, pack: CriteriaPack, settings: Settings, parent=None):
        super().__init__(parent)
        self.pack, self.settings = pack, settings

    def run(self) -> None:
        try:
            from app.llm import bench
            from app.llm.backend import get_backend

            backend = get_backend(self.settings.resolved_model_path(), self.settings.llm_threads or None)
            self.finished_text.emit(bench.render(bench.run(self.pack, backend, self.settings.llm_mode)))
        except Exception as exc:
            self.finished_text.emit(f"모델 시험 실패: {type(exc).__name__}: {exc}")


class SettingsView(QWidget):
    settings_changed = Signal(object)

    def __init__(self, pack: CriteriaPack, settings: Settings, settings_path: Path | None = None, parent=None):
        super().__init__(parent)
        self.pack, self.settings, self.settings_path = pack, settings, settings_path
        self.worker: BenchWorker | None = None

        self.enabled = QCheckBox("옵션 모드 사용: 언어모델 추가 검토 (끄면 기본 모드: 지침 기반 검토만)")
        self.model = QLineEdit()
        self.model.setPlaceholderText(f"비워 두면 기본 모델({DEFAULT_MODEL['name']}) 사용")
        self.browse = QPushButton("찾아보기")
        self.mode = QComboBox()
        self.mode.addItem("선별 - 주제 낱말이 있는 부분만 판단(빠름)", "선별")
        self.mode.addItem("정밀 - 본문 전체를 판단(느림)", "정밀")
        self.threads = QSpinBox()
        self.threads.setRange(0, 64)
        self.threads.setSpecialValueText("자동")
        self.max_chunks = QSpinBox()
        self.max_chunks.setRange(1, 1000)
        self.default_button = QPushButton("기본 모델 적용")
        self.save_button = QPushButton("저장")
        self.bench_button = QPushButton("모델 시험(가상 문항)")
        self.message = QLabel("")
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("모델 시험 결과가 여기에 표시됩니다.")

        row = QHBoxLayout()
        row.addWidget(self.model, 1)
        row.addWidget(self.browse)
        form = QFormLayout()
        form.addRow(self.enabled)
        form.addRow("모델 파일", row)
        form.addRow("판단 범위", self.mode)
        form.addRow("사용할 CPU 스레드", self.threads)
        form.addRow("파일당 최대 판단 구간", self.max_chunks)
        buttons = QHBoxLayout()
        buttons.addWidget(self.default_button)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.bench_button)
        buttons.addStretch(1)
        guide = QLabel(GUIDE)
        guide.setObjectName("notices")
        guide.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(guide)
        self.license_notice = QLabel(f"{INTERNAL_NOTICE}\n{MODEL_NOTICE}")
        self.license_notice.setObjectName("disclaimer")
        self.license_notice.setWordWrap(True)
        layout.addWidget(self.license_notice)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(self.message)
        layout.addWidget(self.output, 1)

        self.browse.clicked.connect(self._browse)
        self.save_button.clicked.connect(self.save)
        self.default_button.clicked.connect(self.apply_default)
        self.bench_button.clicked.connect(self.run_bench)
        self._load(settings)

    def _load(self, s: Settings) -> None:
        self.enabled.setChecked(s.llm_enabled)
        self.model.setText(s.model_path)
        self.mode.setCurrentIndex(max(0, self.mode.findData(s.llm_mode)))
        self.threads.setValue(s.llm_threads)
        self.max_chunks.setValue(s.llm_max_chunks)

    def current(self) -> Settings:
        return Settings(llm_enabled=self.enabled.isChecked(), model_path=self.model.text().strip(),
                        llm_mode=self.mode.currentData(), llm_threads=self.threads.value(),
                        llm_max_chunks=self.max_chunks.value())

    def _browse(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "모델 파일 선택", "", "GGUF 모델 (*.gguf);;모든 파일 (*)")
        if name:
            self.model.setText(name)

    def problem(self, s: Settings) -> str:
        path = s.resolved_model_path()
        if not path:
            return f"모델 파일을 지정하세요. 기본 모델은 다음 위치에 두면 됩니다: {default_model_path()}"
        if not Path(path).is_file():
            return f"모델 파일이 없습니다: {path}"
        return ""

    def apply_default(self) -> bool:
        """기본 모델을 쓰도록 설정한다. 화면에서는 내려받지 않는다(인터넷 연결을 쓰지 않음)."""
        path = default_model_path()
        if not path.is_file():
            self.message.setText(
                f"기본 모델 파일이 없습니다. {DEFAULT_MODEL['filename']} 파일을 다음 위치에 두세요: {path}\n"
                "인터넷망 PC에서는 명령줄에서 python -m app llm setup 으로 내려받을 수 있습니다.")
            return False
        self.model.setText("")
        self.enabled.setChecked(True)
        return self.save()

    def save(self) -> bool:
        s = self.current()
        problem = self.problem(s) if s.llm_enabled else ""
        if problem:
            self.message.setText(problem + " 저장하지 않았습니다.")
            return False
        s.save(self.settings_path)
        self.settings = s
        self.message.setText("저장했습니다. 다음 검토부터 적용됩니다.")
        self.settings_changed.emit(s)
        return True

    def run_bench(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        s = self.current()
        problem = self.problem(s)
        if problem:
            self.message.setText(problem)
            return
        self.message.setText("모델 시험 중... 사무용 PC에서는 몇 분 걸릴 수 있습니다.")
        self.bench_button.setEnabled(False)
        self.worker = BenchWorker(self.pack, s, self)
        self.worker.finished_text.connect(self._bench_done)
        self.worker.start()

    def _bench_done(self, text: str) -> None:
        self.output.setPlainText(text)
        self.message.setText("모델 시험이 끝났습니다.")
        self.bench_button.setEnabled(True)
