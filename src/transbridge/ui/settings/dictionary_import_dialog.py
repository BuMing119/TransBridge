# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Fixed-layout modal dialog for creating or appending a named main library from external files."""

from __future__ import annotations

import logging
from pathlib import Path
from threading import Event

from PyQt6.QtCore import pyqtSlot
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.contracts import RequestContext
from transbridge.application.io.contracts import FormatId
from transbridge.application.projects.dictionary_apply import dictionary_library
from transbridge.application.projects.dictionary_main_import import (
    MainLibraryImportRequest,
    MainLibraryImportResult,
    import_main_library_from_file,
)
from transbridge.config.text_encoding import TextEncodings
from transbridge.translation_memory.library import DictionaryLibrary
from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import (
    ComponentKind,
    ComponentStyle,
    SemanticState,
    configure_dialog,
)
from transbridge.ui.workers import ApiWorker

from .page_common import section_divider, section_heading

_logger = logging.getLogger(__name__)

_PRIMARY_FORMATS: tuple[tuple[str, str | None], ...] = (
    ("自动识别文件内容", None),
    ("插件 (.esp / .esm / .esl)", FormatId.PLUGIN_SSE.value),
    ("ESP-ESM Translator (.eet)", FormatId.BINARY_EET.value),
    ("ESP-ESM Translator XML (.xml)", FormatId.XML_EET.value),
    ("xTranslator XML (.xml)", FormatId.XML_XT.value),
    ("xTranslator SST (.sst SSU8)", FormatId.SST_SSU8.value),
    ("xTranslator SST (.sst SSU9)", FormatId.SST_SSU9.value),
    ("DSD JSON (.json)", FormatId.JSON_DSD.value),
    ("ParaTranz JSON (.json)", FormatId.JSON_PARATRANZ.value),
)

_PAIR_MODES: tuple[tuple[str, str], ...] = (
    ("无（主文件已包含双语译文）", "none"),
    ("配对译文文件（已汉化插件 / EET / XML / SST / JSON）", "file"),
    ("Strings 目录（.strings / .dlstrings / .ilstrings）", "strings-directory"),
)

_PLUGIN_SUFFIXES = {".esp", ".esm", ".esl"}


class MainLibraryImportDialog(QDialog):
    """Create or append a named main dictionary library from external bilingual files."""

    def __init__(
        self,
        context: object,
        *,
        mode: str = "create",
        target_main: str = "",
        base_dir: Path | None = None,
        target_library: DictionaryLibrary | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        configure_dialog(self)
        if mode not in {"create", "append"}:
            raise ValueError(f"unsupported import mode: {mode}")
        self._context = context
        self._mode = mode
        self._target_main = target_main.strip()
        self._base_dir = base_dir
        self._target_library = target_library
        if mode == "append" and self._target_library is None:
            self._target_library = dictionary_library(context, base_dir)
        self._worker: ApiWorker | None = None
        self._cancel = Event()
        self._closed = False
        self.result_data: MainLibraryImportResult | None = None

        title = "导入新建主库" if mode == "create" else f"追加导入到主库：{self._target_main}"
        self.setWindowTitle(title)
        configure_accessible_widget(self, name=title, description="选择外部双语文件或插件配对译文导入主库")
        self.setFixedWidth(600)
        self._build_ui()
        self._update_pairing_guidance()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        root.addWidget(section_heading("目标主库", self))
        target_form = QFormLayout()
        if self._mode == "create":
            self.name_edit = QLineEdit(self._target_main, self)
            self.name_edit.setPlaceholderText("例如：大学汉化、官方繁中参考库")
            ComponentStyle.apply_static(self.name_edit, ComponentKind.INPUT)
            configure_accessible_widget(self.name_edit, name="主库名称")
            self.name_edit.textChanged.connect(self._sync_submit_state)
            target_form.addRow("主库名称", self.name_edit)
            self.activate_check = QCheckBox("导入完成后设为当前启用主库", self)
            target_form.addRow("", self.activate_check)
        else:
            lib = self._target_library
            self.name_label = QLabel(
                f"{self._target_main}（{lib.game} · {lib.source_locale} → {lib.target_locale}）", self
            )
            target_form.addRow("追加目标", self.name_label)
            self.name_edit = None
            self.activate_check = None
        root.addLayout(target_form)
        root.addWidget(section_divider(self))

        root.addWidget(section_heading("来源文件", self))
        source_form = QFormLayout()
        source_row = QHBoxLayout()
        self.source_edit = QLineEdit(self)
        self.source_edit.setPlaceholderText("选择双语文件（EET / XML / SST / JSON）或原版插件（ESP / ESM / ESL）")
        ComponentStyle.apply_static(self.source_edit, ComponentKind.INPUT)
        self.source_edit.textChanged.connect(self._update_pairing_guidance)
        self.browse_source_btn = QPushButton("浏览…", self)
        ComponentStyle.apply_static(self.browse_source_btn, ComponentKind.BUTTON)
        self.browse_source_btn.clicked.connect(self._browse_source)
        source_row.addWidget(self.source_edit, 1)
        source_row.addWidget(self.browse_source_btn)
        source_form.addRow("文件路径", source_row)

        self.format_combo = QComboBox(self)
        ComponentStyle.apply_static(self.format_combo, ComponentKind.INPUT)
        for label, value in _PRIMARY_FORMATS:
            self.format_combo.addItem(label, value)
        self.format_combo.currentIndexChanged.connect(self._update_pairing_guidance)
        source_form.addRow("文件格式", self.format_combo)
        root.addLayout(source_form)
        root.addWidget(section_divider(self))

        root.addWidget(section_heading("配对译文来源", self))
        self.pair_hint_label = QLabel(self)
        self.pair_hint_label.setWordWrap(True)
        root.addWidget(self.pair_hint_label)
        pair_form = QFormLayout()

        self.pair_mode_combo = QComboBox(self)
        ComponentStyle.apply_static(self.pair_mode_combo, ComponentKind.INPUT)
        for label, value in _PAIR_MODES:
            self.pair_mode_combo.addItem(label, value)
        self.pair_mode_combo.currentIndexChanged.connect(self._on_pair_mode_changed)
        pair_form.addRow("配对方式", self.pair_mode_combo)

        pair_row = QHBoxLayout()
        self.pair_path_edit = QLineEdit(self)
        ComponentStyle.apply_static(self.pair_path_edit, ComponentKind.INPUT)
        self.pair_path_edit.textChanged.connect(self._sync_submit_state)
        self.browse_pair_btn = QPushButton("浏览…", self)
        ComponentStyle.apply_static(self.browse_pair_btn, ComponentKind.BUTTON)
        self.browse_pair_btn.clicked.connect(self._browse_pair)
        pair_row.addWidget(self.pair_path_edit, 1)
        pair_row.addWidget(self.browse_pair_btn)
        pair_form.addRow("译文路径", pair_row)

        defaults_repo = getattr(self._context, "text_encoding_defaults", None)
        default_lang = "chinese"
        if defaults_repo is not None:
            try:
                loaded_lang = getattr(defaults_repo.load(), "target_language", "") or ""
                if loaded_lang.strip():
                    default_lang = loaded_lang.strip()
            except Exception:  # noqa: BLE001
                pass
        self.strings_lang_edit = QLineEdit(default_lang, self)
        self.strings_lang_edit.setPlaceholderText("例如：chinese")
        ComponentStyle.apply_static(self.strings_lang_edit, ComponentKind.INPUT)
        pair_form.addRow("Strings 语言", self.strings_lang_edit)
        root.addLayout(pair_form)

        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        ComponentStyle.apply_static(self.progress, ComponentKind.PROGRESS)
        root.addWidget(self.progress)

        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)
        ComponentStyle.apply_static(self.status_label, ComponentKind.NOTIFICATION)
        self.status_label.setVisible(False)
        root.addWidget(self.status_label)

        box = QDialogButtonBox(self)
        self.import_btn = box.addButton("开始导入", QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_btn = box.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
        ComponentStyle.apply_static(self.import_btn, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self.import_btn, SemanticState.PRIMARY)
        ComponentStyle.apply_static(self.cancel_btn, ComponentKind.BUTTON)
        self.import_btn.clicked.connect(self._start_import)
        self.cancel_btn.clicked.connect(self._on_cancel)
        root.addWidget(box)

        self._on_pair_mode_changed()

    def _is_plugin_selected(self) -> bool:
        if self.format_combo.currentData() == FormatId.PLUGIN_SSE.value:
            return True
        text = self.source_edit.text().strip()
        return Path(text).suffix.lower() in _PLUGIN_SUFFIXES if text else False

    def _update_pairing_guidance(self) -> None:
        plugin_mode = self._is_plugin_selected()
        if plugin_mode:
            self.pair_hint_label.setText(
                "插件文件仅包含原文：必须选择配对的译文来源（已汉化插件、Strings 目录、EET、XML、SST 或 JSON）。"
            )
            ComponentStyle.apply_state(self.pair_hint_label, SemanticState.WARNING)
            if self.pair_mode_combo.currentData() == "none":
                index = self.pair_mode_combo.findData("file")
                if index >= 0:
                    self.pair_mode_combo.setCurrentIndex(index)
        else:
            self.pair_hint_label.setText("双语文件（EET / XML / SST / JSON）通常无需配对；若需补全译文也可在此指定。")
            ComponentStyle.apply_state(self.pair_hint_label, SemanticState.INFO)
        self._sync_submit_state()

    def _on_pair_mode_changed(self) -> None:
        mode = self.pair_mode_combo.currentData()
        has_pair = mode != "none"
        self.pair_path_edit.setEnabled(has_pair)
        self.browse_pair_btn.setEnabled(has_pair)
        self.strings_lang_edit.setEnabled(mode == "strings-directory")
        if mode == "strings-directory":
            self.pair_path_edit.setPlaceholderText("选择包含 *_Chinese.strings 的目录")
        elif mode == "file":
            self.pair_path_edit.setPlaceholderText("选择已汉化插件、EET、XML、SST 或 JSON 译文文件")
        else:
            self.pair_path_edit.setPlaceholderText("无需配对译文文件")
        self._sync_submit_state()

    def _missing_requirement(self) -> str:
        main_name = self.name_edit.text().strip() if self.name_edit is not None else self._target_main
        if not main_name:
            return "请输入主库名称。"
        if not self.source_edit.text().strip():
            return "请选择来源文件。"
        pair_mode = self.pair_mode_combo.currentData()
        translation_path = self.pair_path_edit.text().strip() if pair_mode != "none" else ""
        if self._is_plugin_selected() and not translation_path:
            return "插件文件仅包含原文，必须指定配对译文来源后才能导入主库。"
        if pair_mode != "none" and not translation_path:
            return "请指定配对译文路径，或将配对方式切换为「无」。"
        return ""

    def _sync_submit_state(self) -> None:
        if self._worker is not None:
            return
        self.import_btn.setEnabled(not self._missing_requirement())

    def _browse_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择主库导入文件",
            "",
            "支持的文件 (*.esp *.esm *.esl *.eet *.xml *.sst *.json);;所有文件 (*.*)",
        )
        if path:
            self.source_edit.setText(path)

    def _browse_pair(self) -> None:
        if self.pair_mode_combo.currentData() == "strings-directory":
            path = QFileDialog.getExistingDirectory(self, "选择 Strings 目录")
        else:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "选择配对译文文件",
                "",
                "支持的译文文件 (*.esp *.esm *.esl *.eet *.xml *.sst *.json);;所有文件 (*.*)",
            )
        if path:
            self.pair_path_edit.setText(path)

    def _set_status(self, message: str, *, error: bool = False) -> None:
        self.status_label.setText(message)
        self.status_label.setVisible(bool(message))
        ComponentStyle.apply_state(self.status_label, SemanticState.ERROR if error else SemanticState.INFO)

    def _set_busy(self, busy: bool) -> None:
        self.import_btn.setEnabled(not busy)
        self.source_edit.setEnabled(not busy)
        self.browse_source_btn.setEnabled(not busy)
        self.format_combo.setEnabled(not busy)
        self.pair_mode_combo.setEnabled(not busy)
        if self.name_edit is not None:
            self.name_edit.setEnabled(not busy)
        if self.activate_check is not None:
            self.activate_check.setEnabled(not busy)
        self.pair_path_edit.setEnabled(not busy and self.pair_mode_combo.currentData() != "none")
        self.browse_pair_btn.setEnabled(not busy and self.pair_mode_combo.currentData() != "none")
        self.strings_lang_edit.setEnabled(not busy and self.pair_mode_combo.currentData() == "strings-directory")
        self.progress.setVisible(busy)
        self.cancel_btn.setText("取消导入" if busy else "取消")
        self.cancel_btn.setEnabled(True)
        if not busy:
            self._sync_submit_state()

    def _build_request(self) -> MainLibraryImportRequest:
        main_name = self.name_edit.text().strip() if self.name_edit is not None else self._target_main
        if not main_name:
            raise ValueError("请输入主库名称。")
        source_path = self.source_edit.text().strip()
        if not source_path or not Path(source_path).is_file():
            raise ValueError("请选择有效的来源文件。")
        pair_mode = self.pair_mode_combo.currentData()
        translation_path = self.pair_path_edit.text().strip() if pair_mode != "none" else ""
        if self._is_plugin_selected() and not translation_path:
            raise ValueError("插件文件仅包含原文，必须指定配对译文来源后才能导入主库。")
        if pair_mode == "file" and (not translation_path or not Path(translation_path).is_file()):
            raise ValueError("请选择有效的配对译文文件。")
        if pair_mode == "strings-directory" and (not translation_path or not Path(translation_path).is_dir()):
            raise ValueError("请选择有效的 Strings 目录。")

        lib = self._target_library or dictionary_library(self._context, self._base_dir)
        defaults_repo = getattr(self._context, "text_encoding_defaults", None)
        encodings = defaults_repo.load() if defaults_repo is not None else TextEncodings()
        return MainLibraryImportRequest(
            source_path=source_path,
            main_name=main_name,
            create_new=self._mode == "create",
            game=lib.game,
            source_locale=lib.source_locale,
            target_locale=lib.target_locale,
            base_dir=lib.base_dir,
            format_hint=self.format_combo.currentData(),
            translation_path=translation_path or None,
            translation_format_hint="strings-directory" if pair_mode == "strings-directory" else None,
            strings_lang=self.strings_lang_edit.text().strip() or "chinese",
            activate=bool(self.activate_check is not None and self.activate_check.isChecked()),
            **encodings.read_options(),
        )

    def _start_import(self) -> None:
        if self._worker is not None:
            return
        try:
            request = self._build_request()
        except Exception as exc:  # noqa: BLE001 - validate before spawning worker
            self._set_status(str(exc), error=True)
            return

        self._cancel = Event()
        self._set_busy(True)
        self._set_status("正在解析并导入主库，请稍候…")
        runtime_ctx = getattr(self._context, "runtime_context", None) or RequestContext("ui.settings.dictionary")
        worker = ApiWorker(
            import_main_library_from_file,
            request,
            runtime_ctx,
            cancellation=self._cancel,
            route_http_errors=False,
            report_api_status=False,
            cancel_read_on_close=self._cancel.set,
        )
        worker.result.connect(self._on_imported)
        worker.error.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    @pyqtSlot(object)
    def _on_imported(self, result: MainLibraryImportResult) -> None:
        if self._closed or self.sender() is not self._worker:
            return
        self.result_data = result
        self.accept()

    @pyqtSlot(str)
    def _on_failed(self, message: str) -> None:
        if self._closed or self.sender() is not self._worker:
            return
        self._set_status(message or "主库导入失败。", error=True)

    @pyqtSlot()
    def _on_finished(self) -> None:
        if self.sender() is self._worker:
            self._worker = None
            if not self._closed:
                self._set_busy(False)

    def _on_cancel(self) -> None:
        if self._worker is not None:
            self._cancel.set()
            self.cancel_btn.setEnabled(False)
            self._set_status("正在取消导入…")
            return
        self.reject()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._closed = True
        self._cancel.set()
        super().closeEvent(event)

    def reject(self) -> None:
        self._closed = True
        self._cancel.set()
        super().reject()


__all__ = ["MainLibraryImportDialog"]
