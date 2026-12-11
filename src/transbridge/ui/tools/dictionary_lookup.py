# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Read-only current-dictionary search view and compatibility dialog."""

from __future__ import annotations

import logging
from threading import Event

from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from transbridge.application.projects.dictionary_apply import dictionary_library
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle, SemanticState
from transbridge.ui.foundation.components.review import wrap_table_surface
from transbridge.ui.shell.dictionary_events import dictionary_events
from transbridge.ui.tools.dictionary_results import DictionaryResultsTable
from transbridge.ui.tools.terminology.async_row_filter import AsyncRowFilter
from transbridge.ui.tools.terminology.row_search import RowMatches, SearchDocument
from transbridge.ui.workers import ApiWorker

_logger = logging.getLogger(__name__)
_RawRow = tuple[str, str, str, str]  # (original, translation, library_name, source_mod)
_DisplayRow = tuple[str, str, str, str]  # (original, translation, library_label, source_mod)


def _format_library_label(library_name: str) -> str:
    return "个人库" if not library_name else f"主库：{library_name}"


def _load_rows(library, cancelled: Event) -> tuple[tuple[_RawRow, ...], tuple[str, ...]]:
    rows: list[_RawRow] = []
    for row in library.library_entries():
        if cancelled.is_set():
            return (), ()
        rows.append(row)
    if cancelled.is_set():
        return (), ()
    mains = tuple(library.list_mains())
    return tuple(rows), mains


class CurrentDictionaryView(QWidget):
    """Embeddable current-partition dictionary lookup with library filtering and copy."""

    scope_changed = pyqtSignal(str)

    def __init__(self, ctx, parent: QWidget | None = None, *, base_dir=None, show_footer: bool = True) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._base_dir = base_dir
        self._scope = self._context_scope()
        self._scope_text = ""
        self._worker: ApiWorker | None = None
        self._cancel = Event()
        self._closed = False
        self._all_rows: tuple[_RawRow, ...] = ()
        self._rows: tuple[_DisplayRow, ...] = ()
        self._loaded_once = False
        self._warned_error_key: tuple[object, str] | None = None
        self._filter = AsyncRowFilter(self)

        layout = QVBoxLayout(self)
        if not show_footer:
            layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        query = QHBoxLayout()
        query.setSpacing(8)
        self._search = QLineEdit(self)
        ComponentStyle.apply_static(self._search, ComponentKind.INPUT)
        self._search.setClearButtonEnabled(True)
        self._search.setPlaceholderText("搜索当前词典中的原文或译文…")
        self._search.setAccessibleName(self._search.placeholderText())
        query.addWidget(self._search, 1)

        query.addWidget(QLabel("所属库", self))
        self._library_combo = QComboBox(self)
        ComponentStyle.apply_static(self._library_combo, ComponentKind.INPUT)
        self._library_combo.setAccessibleName("所属库筛选")
        self._library_combo.addItem("全部库", None)
        self._library_combo.addItem("个人库", "")
        self._library_combo.currentIndexChanged.connect(self._apply_library_filter)
        query.addWidget(self._library_combo)

        self._count = QLabel(self)
        self._count.setProperty("tbCountBadge", True)
        query.addWidget(self._count)
        layout.addLayout(query)

        self._content_stack = QStackedWidget(self)
        self._table = DictionaryResultsTable(self._content_stack)
        self._content_stack.addWidget(wrap_table_surface(self._table, self._content_stack))

        empty_surface = QFrame(self._content_stack)
        empty_surface.setProperty("tbEmptySurface", True)
        empty_layout = QVBoxLayout(empty_surface)
        empty_layout.setContentsMargins(24, 32, 24, 32)
        empty_layout.addStretch(1)
        self._empty_title = QLabel("当前范围尚未存入词典词条", empty_surface)
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_title.setProperty("tbSectionHeading", True)
        self._empty_desc = QLabel(empty_surface)
        self._empty_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_desc.setWordWrap(True)
        self._empty_desc.setProperty("tbSecondary", True)
        empty_layout.addWidget(self._empty_title)
        empty_layout.addWidget(self._empty_desc)
        empty_layout.addStretch(1)
        self._content_stack.addWidget(empty_surface)
        layout.addWidget(self._content_stack, 1)

        self._table.selectionModel().selectionChanged.connect(self._sync_copy_state)
        self._table.doubleClicked.connect(lambda _index: self.copy_selected_translation())

        self._status = QLabel(self)
        self._status.setWordWrap(True)
        self._copy_btn = QPushButton("复制译文", self)
        self._copy_btn.setEnabled(False)
        self._copy_btn.setAutoDefault(False)
        ComponentStyle.apply_static(self._copy_btn, ComponentKind.BUTTON)
        ComponentStyle.apply_state(self._copy_btn, SemanticState.PRIMARY)
        self._copy_btn.clicked.connect(self.copy_selected_translation)
        if show_footer:
            footer = QHBoxLayout()
            self.attach_footer(footer)
            layout.addLayout(footer)

        self._search.textChanged.connect(self._filter.set_query)
        self._filter.matches_changed.connect(self._show_matches)
        self._filter.status_changed.connect(self._search_status)

        for name in ("collection_changed", "project_changed", "project_installed", "variant_changed"):
            if (signal := getattr(ctx, name, None)) is not None:
                signal.connect(self._context_changed)
        if (signal := getattr(ctx, "text_encodings_changed", None)) is not None:
            signal.connect(self.refresh_scope)
        dictionary_events().libraries_changed.connect(self.refresh_scope)
        self.refresh_scope()

    def attach_footer(self, layout: QHBoxLayout) -> None:
        layout.addWidget(self._status, 1)
        layout.addWidget(self._copy_btn)

    def focus_query(self, text: str | None = None) -> None:
        if text is not None:
            self._search.setText(text)
        self._search.setFocus()
        self._search.selectAll()

    def copy_selected_translation(self) -> None:
        row = self._table.selected_row()
        application = QApplication.instance()
        if row is None or application is None:
            return
        application.clipboard().setText(row[1])
        ComponentStyle.apply_state(self._status, SemanticState.INFO)
        self._status.setText("译文已复制到剪贴板。")

    def _sync_copy_state(self) -> None:
        self._copy_btn.setEnabled(self._table.selected_row() is not None)

    @property
    def current_scope_text(self) -> str:
        return self._scope_text

    def _set_scope_text(self, text: str) -> None:
        if text != self._scope_text:
            self._scope_text = text
            self.scope_changed.emit(text)

    def _context_scope(self):
        return getattr(self._ctx, "active_project_id", None), getattr(self._ctx, "game_profile", None)

    def _context_changed(self, *_args) -> None:
        scope = self._context_scope()
        if scope != self._scope:
            self._scope = scope
            self._warned_error_key = None
            self.refresh_scope()

    def refresh_scope(self) -> None:
        if self._closed:
            return
        self._cancel.set()
        self._worker = None
        self._all_rows = ()
        self._rows = ()
        self._loaded_once = False
        self._filter.set_rows((), _search_document)
        self._count.clear()
        self._status.clear()
        self._content_stack.setCurrentIndex(0)
        ComponentStyle.apply_state(self._status, SemanticState.INFO)
        self._copy_btn.setEnabled(False)
        try:
            library = dictionary_library(self._ctx, self._base_dir)
            self._set_scope_text(f"当前范围：{library.game} · {library.source_locale} → {library.target_locale}")
            self._cancel = Event()
            worker = ApiWorker(
                _load_rows,
                library,
                self._cancel,
                route_http_errors=False,
                report_api_status=False,
                cancel_read_on_close=self._cancel.set,
            )
            worker.result.connect(self._loaded)
            worker.error.connect(self._failed_reading)
            worker.finished.connect(self._finished_reading)
            worker.finished.connect(worker.deleteLater)
            self._worker = worker
            worker.start()
        except Exception as exc:
            _logger.exception("无法加载查询词典")
            self._set_scope_text("")
            if self._worker is not None:
                self._worker.deleteLater()
                self._worker = None
            self._show_read_error(str(exc))

    @pyqtSlot(object)
    def _loaded(self, payload: tuple[tuple[_RawRow, ...], tuple[str, ...]]) -> None:
        if self._closed or self.sender() is not self._worker:
            return
        self._loaded_once = True
        self._warned_error_key = None
        ComponentStyle.apply_state(self._status, SemanticState.INFO)
        self._status.clear()
        rows, mains = payload
        self._all_rows = rows
        self._rebuild_library_choices(rows, mains)
        self._apply_library_filter()

    @pyqtSlot(str)
    def _failed_reading(self, message: str) -> None:
        if self._closed or self.sender() is not self._worker:
            return
        _logger.warning("无法加载当前词典：%s", message)
        self._show_read_error(message)

    def _show_read_error(self, message: str) -> None:
        self._all_rows = ()
        self._rows = ()
        self._table.replace_results((), self._search.text().strip())
        self._count.clear()
        self._copy_btn.setEnabled(False)
        unsupported = "不支持的词典文件" in message
        text = "检测到不支持的词典文件，无法读取。" if unsupported else (message.strip() or "无法读取词典。")
        self._empty_title.setText("无法读取词典")
        self._empty_desc.setText(text)
        self._content_stack.setCurrentIndex(1)
        self._status.setText(text)
        ComponentStyle.apply_state(self._status, SemanticState.ERROR)
        error_key = (self._scope, text)
        if self._warned_error_key != error_key:
            self._warned_error_key = error_key
            QMessageBox.warning(self, "不支持的词典文件" if unsupported else "词典读取失败", text)

    def _rebuild_library_choices(self, rows: tuple[_RawRow, ...], mains: tuple[str, ...]) -> None:
        selected = self._library_combo.currentData()
        names = list(dict.fromkeys([*mains, *(row[2] for row in rows if row[2])]))
        previous = self._library_combo.blockSignals(True)
        try:
            self._library_combo.clear()
            self._library_combo.addItem("全部库", None)
            self._library_combo.addItem("个人库", "")
            for name in names:
                self._library_combo.addItem(f"主库：{name}", name)
            idx = self._library_combo.findData(selected)
            self._library_combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._library_combo.blockSignals(previous)

    def _apply_library_filter(self) -> None:
        if self._closed:
            return
        selected = self._library_combo.currentData()
        filtered = (row for row in self._all_rows if selected is None or row[2] == selected)
        self._rows = tuple(
            (original, translation, _format_library_label(lib_name), source_mod)
            for original, translation, lib_name, source_mod in filtered
        )
        self._filter.set_rows(self._rows, _search_document)

    @pyqtSlot()
    def _finished_reading(self) -> None:
        if self.sender() is self._worker:
            self._worker = None

    def _show_matches(self, matches: RowMatches) -> None:
        query = self._search.text().strip()
        rows = (
            self._rows
            if isinstance(matches.rows, range) and len(matches.rows) == len(self._rows)
            else tuple(self._rows[i] for i in matches.rows)
        )
        self._table.replace_results(rows, query)
        self._count.setText(f"{len(rows)} 条结果")
        if rows:
            self._content_stack.setCurrentIndex(0)
        elif self._loaded_once:
            if not self._all_rows:
                self._empty_title.setText("当前范围尚未存入词典词条")
                self._empty_desc.setText(
                    "在工作台保存工程或通过菜单「翻译 → 存入词典」后，词条会显示在这里；也可在通用设置中导入主库。"
                )
            else:
                self._empty_title.setText("未找到匹配的词条")
                self._empty_desc.setText("请尝试更换关键词，或把「所属库」切换为「全部库」。")
            self._content_stack.setCurrentIndex(1)
        self._sync_copy_state()

    def _search_status(self, pending: bool, error: str) -> None:
        if pending or error:
            self._table.replace_results((), self._search.text().strip())
            self._count.clear()
            self._copy_btn.setEnabled(False)
        if error:
            _logger.warning("词典查询失败：%s", error)

    def close_view(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._cancel.set()
        self._filter.close()
        try:
            dictionary_events().libraries_changed.disconnect(self.refresh_scope)
        except (TypeError, RuntimeError):
            pass
        for name in ("collection_changed", "project_changed", "project_installed", "variant_changed"):
            if (signal := getattr(self._ctx, name, None)) is not None:
                try:
                    signal.disconnect(self._context_changed)
                except (TypeError, RuntimeError):
                    pass
        if (signal := getattr(self._ctx, "text_encodings_changed", None)) is not None:
            try:
                signal.disconnect(self.refresh_scope)
            except (TypeError, RuntimeError):
                pass


class DictionaryLookupDialog(QDialog):
    """Compatibility standalone dialog hosting CurrentDictionaryView."""

    def __init__(self, ctx, parent=None, *, base_dir=None):
        super().__init__(parent)
        self.setWindowTitle("词典查询")
        self.resize(860, 560)
        layout = QVBoxLayout(self)
        self.view = CurrentDictionaryView(ctx, self, base_dir=base_dir)
        layout.addWidget(self.view, 1)
        self.finished.connect(self.view.close_view)
        self.view._search.setFocus()

    @property
    def _search(self) -> QLineEdit:
        return self.view._search

    @property
    def _library_combo(self) -> QComboBox:
        return self.view._library_combo

    @property
    def _table(self) -> DictionaryResultsTable:
        return self.view._table

    @property
    def _count(self) -> QLabel:
        return self.view._count

    @property
    def _copy_btn(self) -> QPushButton:
        return self.view._copy_btn

    @property
    def _worker(self) -> ApiWorker | None:
        return self.view._worker

    @property
    def _filter(self) -> AsyncRowFilter:
        return self.view._filter

    def focus_query(self, text: str | None = None) -> None:
        self.view.focus_query(text)

    def refresh_scope(self) -> None:
        self.view.refresh_scope()

    def copy_selected_translation(self) -> None:
        self.view.copy_selected_translation()


def _search_document(row: _DisplayRow) -> SearchDocument:
    return SearchDocument(row[:2])


__all__ = ["CurrentDictionaryView", "DictionaryLookupDialog"]
