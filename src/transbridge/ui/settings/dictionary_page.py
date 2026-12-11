# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Settings page for workbench translation dictionary behavior and named main libraries."""

from __future__ import annotations

import logging
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from transbridge.application.projects.dictionary_apply import dictionary_library
from transbridge.config.dictionary_preferences import DictionaryPreferences, dictionary_preferences
from transbridge.translation_memory.library import DictionaryLibrary, MainLibrarySummary
from transbridge.ui.foundation.accessibility import configure_accessible_widget
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import wrap_review_table
from transbridge.ui.shell.dictionary_events import dictionary_events
from transbridge.ui.workers import ApiWorker

from .dictionary_import_dialog import MainLibraryImportDialog
from .page_common import SettingsPage, readonly_info_field, section_divider, section_heading

_logger = logging.getLogger(__name__)


def _read_summaries(library: DictionaryLibrary) -> list[MainLibrarySummary]:
    return library.list_main_summaries()


def _select_main(library: DictionaryLibrary, name: str) -> list[MainLibrarySummary]:
    library.select_main(name)
    return library.list_main_summaries()


def _delete_main(library: DictionaryLibrary, name: str) -> list[MainLibrarySummary]:
    library.delete_main(name)
    return library.list_main_summaries()


def _library_scope_key(library: DictionaryLibrary) -> tuple[Path, str, str, str]:
    return (library.base_dir, library.game, library.source_locale, library.target_locale)


class DictionarySettingsPage(SettingsPage):
    changed = pyqtSignal()

    def __init__(
        self,
        app_context: object,
        parent=None,
        *,
        base_dir: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._context = app_context
        self._base_dir = base_dir
        self._worker: ApiWorker | None = None
        self._load_generation: int = 0
        self._loaded_library: DictionaryLibrary | None = None
        self._loaded_scope: tuple[Path, str, str, str] | None = None
        self._pending_refresh = True
        self._pending_warning: tuple[str, str] | None = None
        self._warned_error_key: tuple[tuple[Path, str, str, str] | None, str] | None = None
        self._summaries: tuple[MainLibrarySummary, ...] = ()
        self._loaded_save = True
        self._loaded_apply = True
        self._disposed = False

        self._build_ui()
        self._sync_partition_info()
        self._load_preferences()
        self._connect_events()
        self._sync_main_buttons()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._pending_refresh:
            self.refresh_mains()
        if self._pending_warning is not None:
            QTimer.singleShot(0, self._show_pending_warning)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        root.addWidget(section_heading("当前词典范围", self))
        partition_form = QFormLayout()
        partition_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.partition_label = readonly_info_field(self)
        self.storage_label = readonly_info_field(self)
        partition_form.addRow("当前范围", self.partition_label)
        partition_form.addRow("存储目录", self.storage_label)
        root.addLayout(partition_form)
        root.addWidget(section_divider(self))

        root.addWidget(section_heading("自动保存与套用", self))
        self.save_on_save_check = QCheckBox("保存工程时自动存入个人库", self)
        self.apply_on_open_check = QCheckBox("打开文件或新建工程时自动套用词典", self)
        auto_note = QLabel(
            "自动存入仅收录「已翻译 / 已检查 / 已审校」词条，不包含「有疑问」；取消翻译或降级不会删除已有词条。",
            self,
        )
        auto_note.setWordWrap(True)
        auto_note.setProperty("tbSecondary", True)
        self.save_on_save_check.toggled.connect(self._on_toggle_changed)
        self.apply_on_open_check.toggled.connect(self._on_toggle_changed)
        root.addWidget(self.save_on_save_check)
        root.addWidget(self.apply_on_open_check)
        root.addWidget(auto_note)
        root.addWidget(section_divider(self))

        root.addWidget(section_heading("主库管理", self))
        main_hint = QLabel(
            "主库用于挂载参考译库（如大学汉化或外部双语词库），当前范围同时仅可启用一个主库；套用词典时个人库优先于主库。",
            self,
        )
        main_hint.setWordWrap(True)
        main_hint.setProperty("tbSecondary", True)
        root.addWidget(main_hint)

        self.mains_table = QTableWidget(0, 3, self)
        self.mains_table.setHorizontalHeaderLabels(("主库名称", "词条数", "状态"))
        self.mains_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.mains_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.mains_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        header = self.mains_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        configure_accessible_widget(self.mains_table, name="主库列表")
        self.mains_table.itemSelectionChanged.connect(self._sync_main_buttons)
        root.addWidget(wrap_review_table(self.mains_table, self), 1)

        actions = QHBoxLayout()
        self.create_import_btn = QPushButton("导入新建主库…", self)
        self.append_import_btn = QPushButton("追加导入…", self)
        self.activate_btn = QPushButton("启用主库", self)
        self.deactivate_btn = QPushButton("停用主库", self)
        self.delete_btn = QPushButton("删除主库…", self)
        for btn, handler in (
            (self.create_import_btn, self._import_new_main),
            (self.append_import_btn, self._append_selected_main),
            (self.activate_btn, self._activate_selected_main),
            (self.deactivate_btn, self._deactivate_main),
        ):
            ComponentStyle.apply_static(btn, ComponentKind.BUTTON)
            btn.clicked.connect(handler)
            actions.addWidget(btn)
        actions.addStretch(1)
        ComponentStyle.apply_static(self.delete_btn, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self.delete_btn, SemanticState.ERROR)
        self.delete_btn.clicked.connect(self._delete_selected_main)
        actions.addWidget(self.delete_btn)
        ComponentStyle.apply_state(self.create_import_btn, SemanticState.PRIMARY)
        root.addLayout(actions)

        self.main_status_label = QLabel(self)
        self.main_status_label.setWordWrap(True)
        ComponentStyle.apply_static(self.main_status_label, ComponentKind.NOTIFICATION)
        self.main_status_label.setVisible(False)
        root.addWidget(self.main_status_label)

    def apply_to_draft(self) -> None:
        return

    @property
    def dirty(self) -> bool:
        return (
            self.save_on_save_check.isChecked() != self._loaded_save
            or self.apply_on_open_check.isChecked() != self._loaded_apply
        )

    def save(self) -> None:
        if not self.dirty:
            return
        prefs: DictionaryPreferences = dictionary_preferences(self._context)
        save_val = self.save_on_save_check.isChecked()
        apply_val = self.apply_on_open_check.isChecked()
        prefs.set_save_on_project_save(save_val)
        prefs.set_apply_on_plugin_open(apply_val)
        self._loaded_save = save_val
        self._loaded_apply = apply_val
        dictionary_events().preferences_changed.emit()

    def _on_toggle_changed(self) -> None:
        self.changed.emit()

    def _connect_events(self) -> None:
        events = dictionary_events()
        events.preferences_changed.connect(self._on_external_preferences_changed)
        events.libraries_changed.connect(self._on_external_libraries_changed)
        for name in ("project_changed", "project_installed", "text_encodings_changed"):
            if (signal := getattr(self._context, name, None)) is not None:
                signal.connect(self._on_scope_changed)

    def _sync_partition_info(self) -> None:
        try:
            lib = dictionary_library(self._context, self._base_dir)
            scope_text = f"{lib.game} · {lib.source_locale} → {lib.target_locale}"
            storage_text = str(lib.base_dir)
            self.partition_label.setText(scope_text)
            self.partition_label.setToolTip(scope_text)
            self.partition_label.setCursorPosition(0)
            self.storage_label.setText(storage_text)
            self.storage_label.setToolTip(storage_text)
            self.storage_label.setCursorPosition(0)
        except Exception as exc:  # noqa: BLE001
            self.partition_label.setText("无法确定当前词典范围")
            self.storage_label.setText(str(exc))

    def _load_preferences(self) -> None:
        try:
            prefs = dictionary_preferences(self._context)
            self._loaded_save = prefs.save_on_project_save
            self._loaded_apply = prefs.apply_on_plugin_open
        except Exception as exc:  # noqa: BLE001
            _logger.exception("无法读取翻译词典偏好")
            self.save_on_save_check.setEnabled(False)
            self.apply_on_open_check.setEnabled(False)
            self._set_main_status(f"无法读取自动词典设置：{exc}", error=True)
            return
        for box, val in ((self.save_on_save_check, self._loaded_save), (self.apply_on_open_check, self._loaded_apply)):
            prev = box.blockSignals(True)
            box.setChecked(val)
            box.blockSignals(prev)

    @pyqtSlot()
    def _on_external_preferences_changed(self) -> None:
        if not self._disposed and not self.dirty:
            self._load_preferences()
            self.changed.emit()

    @pyqtSlot()
    def _on_external_libraries_changed(self) -> None:
        if self._disposed:
            return
        if self._worker is not None:
            self._pending_refresh = True
            self._sync_main_buttons()
            return
        self.refresh_mains()

    @pyqtSlot()
    def _on_scope_changed(self) -> None:
        if self._disposed:
            return
        self._sync_partition_info()
        self._warned_error_key = None
        self._pending_warning = None
        self._clear_loaded_mains()
        self._load_generation += 1
        if self._worker is not None:
            self._pending_refresh = True
            self._set_main_status("正在加载当前范围主库…")
            self._sync_main_buttons()
            return
        self.refresh_mains()

    def _clear_loaded_mains(self) -> None:
        self._summaries = ()
        self._loaded_library = None
        self._loaded_scope = None
        self.mains_table.clearSelection()
        self.mains_table.setRowCount(0)

    def _selected_summary(self) -> MainLibrarySummary | None:
        row = self.mains_table.currentRow()
        if row < 0 or row >= len(self._summaries) or not self.mains_table.selectionModel().hasSelection():
            return None
        return self._summaries[row]

    def _sync_main_buttons(self) -> None:
        busy = self._worker is not None or self._pending_refresh
        loaded = self._loaded_library is not None
        selected = self._selected_summary() if loaded else None
        has_active = loaded and any(item.active for item in self._summaries)
        self.create_import_btn.setEnabled(not busy)
        self.append_import_btn.setEnabled(not busy and loaded and selected is not None)
        self.activate_btn.setEnabled(not busy and loaded and selected is not None and not selected.active)
        self.deactivate_btn.setEnabled(not busy and has_active)
        self.delete_btn.setEnabled(not busy and loaded and selected is not None)

    def _set_main_status(self, message: str, *, error: bool = False) -> None:
        self.main_status_label.setText(message)
        self.main_status_label.setVisible(bool(message))
        ComponentStyle.apply_state(self.main_status_label, SemanticState.ERROR if error else SemanticState.INFO)

    def refresh_mains(self) -> None:
        if self._disposed:
            return
        if self._worker is not None or not self.isVisible():
            self._pending_refresh = True
            self._sync_main_buttons()
            return
        self._pending_refresh = False
        self._clear_loaded_mains()
        try:
            library = dictionary_library(self._context, self._base_dir)
        except Exception as exc:  # noqa: BLE001
            self._set_main_status(f"无法打开当前词典范围：{exc}", error=True)
            self._sync_main_buttons()
            return
        self._load_generation += 1
        self._start_worker(_read_summaries, library, notify_change=False, generation=self._load_generation)

    def _start_worker(
        self,
        fn,
        library: DictionaryLibrary,
        *args,
        notify_change: bool,
        success_message: str = "",
        generation: int | None = None,
    ) -> None:
        if self._worker is not None or self._disposed:
            return
        worker = ApiWorker(fn, library, *args, route_http_errors=False, report_api_status=False)
        worker.setProperty("generation", self._load_generation if generation is None else generation)
        worker.setProperty("library", library)
        worker.setProperty("scope_key", _library_scope_key(library))
        worker.setProperty("notify_change", notify_change)
        worker.setProperty("success_message", success_message)
        worker.result.connect(self._on_worker_result)
        worker.error.connect(self._on_worker_error)
        worker.finished.connect(self._on_worker_finished)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        self._sync_main_buttons()
        worker.start()

    @pyqtSlot(object)
    def _on_worker_result(self, summaries: list[MainLibrarySummary]) -> None:
        sender = self.sender()
        if self._disposed or sender is not self._worker or sender.property("generation") != self._load_generation:
            return
        self._warned_error_key = None
        self._pending_warning = None
        self._loaded_library = sender.property("library")
        self._loaded_scope = sender.property("scope_key")
        selected_name = getattr(self._selected_summary(), "name", None)
        self._summaries = tuple(summaries)
        self.mains_table.setRowCount(0)
        reselect = -1
        for row, summary in enumerate(self._summaries):
            self.mains_table.insertRow(row)
            name_item = QTableWidgetItem(summary.name)
            count_item = QTableWidgetItem(str(summary.record_count))
            count_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            state_item = QTableWidgetItem("已启用" if summary.active else "未启用")
            for col, item in enumerate((name_item, count_item, state_item)):
                item.setToolTip(item.text())
                self.mains_table.setItem(row, col, item)
            if summary.name == selected_name:
                reselect = row
        if reselect >= 0:
            self.mains_table.selectRow(reselect)
        msg = sender.property("success_message") or ""
        if msg:
            self._set_main_status(msg)
        elif not self._summaries:
            self._set_main_status("当前范围尚未导入主库。")
        else:
            self._set_main_status("")
        if sender.property("notify_change"):
            dictionary_events().libraries_changed.emit()

    @pyqtSlot(str)
    def _on_worker_error(self, message: str) -> None:
        sender = self.sender()
        if self._disposed or sender is not self._worker or sender.property("generation") != self._load_generation:
            return
        unsupported = "不支持的词典文件" in message
        text = "检测到不支持的词典文件，无法读取。" if unsupported else (message or "主库操作失败。")
        self._set_main_status(text, error=True)
        error_key = (sender.property("scope_key"), text)
        if self._warned_error_key != error_key:
            self._warned_error_key = error_key
            self._pending_warning = ("不支持的词典文件" if unsupported else "主库操作失败", text)
            self._show_pending_warning()

    def _show_pending_warning(self) -> None:
        if self._pending_warning is not None and self.isVisible() and not self._disposed:
            title, text = self._pending_warning
            self._pending_warning = None
            QMessageBox.warning(self, title, text)

    @pyqtSlot()
    def _on_worker_finished(self) -> None:
        if self.sender() is self._worker:
            self._worker = None
            if not self._disposed:
                if self._pending_refresh:
                    self._pending_refresh = False
                    self.refresh_mains()
                else:
                    self._sync_main_buttons()

    def _resolve_bound_library(self) -> DictionaryLibrary | None:
        if (
            self._worker is not None
            or self._pending_refresh
            or self._loaded_library is None
            or self._loaded_scope is None
        ):
            return None
        try:
            current = dictionary_library(self._context, self._base_dir)
        except Exception as exc:  # noqa: BLE001
            self._set_main_status(f"无法打开当前词典范围：{exc}", error=True)
            return None
        if _library_scope_key(current) != self._loaded_scope:
            self._on_scope_changed()
            return None
        return self._loaded_library

    def _import_new_main(self) -> None:
        try:
            dialog = MainLibraryImportDialog(self._context, mode="create", base_dir=self._base_dir, parent=self)
        except (OSError, RuntimeError, ValueError) as exc:
            self._set_main_status(f"无法读取词典导入设置：{exc}", error=True)
            return
        if dialog.exec() == dialog.DialogCode.Accepted and dialog.result_data is not None:
            res = dialog.result_data
            self._set_main_status(f"已创建主库“{res.main_name}”，共导入 {res.imported_count} 条译文。")
            dictionary_events().libraries_changed.emit()
            self.refresh_mains()

    def _append_selected_main(self) -> None:
        lib = self._resolve_bound_library()
        summary = self._selected_summary()
        if lib is None or summary is None:
            return
        try:
            dialog = MainLibraryImportDialog(
                self._context, mode="append", target_main=summary.name, target_library=lib, parent=self
            )
        except (OSError, RuntimeError, ValueError) as exc:
            self._set_main_status(f"无法读取词典导入设置：{exc}", error=True)
            return
        if dialog.exec() == dialog.DialogCode.Accepted and dialog.result_data is not None:
            res = dialog.result_data
            self._set_main_status(f"已向主库“{res.main_name}”追加 {res.imported_count} 条译文。")
            dictionary_events().libraries_changed.emit()
            self.refresh_mains()

    def _activate_selected_main(self) -> None:
        lib = self._resolve_bound_library()
        summary = self._selected_summary()
        if lib is None or summary is None:
            return
        self._start_worker(
            _select_main, lib, summary.name, notify_change=True, success_message=f"已启用主库“{summary.name}”。"
        )

    def _deactivate_main(self) -> None:
        lib = self._resolve_bound_library()
        if lib is None:
            return
        self._start_worker(_select_main, lib, "", notify_change=True, success_message="已停用主库，当前仅使用个人库。")

    def _delete_selected_main(self) -> None:
        lib = self._resolve_bound_library()
        summary = self._selected_summary()
        if lib is None or summary is None:
            return
        answer = QMessageBox.question(
            self,
            "删除主库",
            f"确定删除主库“{summary.name}”（共 {summary.record_count} 条译文）吗？此操作不可撤销，不会影响个人库。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer is not QMessageBox.StandardButton.Yes:
            return
        self._start_worker(
            _delete_main, lib, summary.name, notify_change=True, success_message=f"已删除主库“{summary.name}”。"
        )

    def dispose(self) -> None:
        self._disposed = True
        events = dictionary_events()
        for sig, slot in (
            (events.preferences_changed, self._on_external_preferences_changed),
            (events.libraries_changed, self._on_external_libraries_changed),
        ):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        for name in ("project_changed", "project_installed", "text_encodings_changed"):
            if (signal := getattr(self._context, name, None)) is not None:
                try:
                    signal.disconnect(self._on_scope_changed)
                except (TypeError, RuntimeError):
                    pass


__all__ = ["DictionarySettingsPage"]
