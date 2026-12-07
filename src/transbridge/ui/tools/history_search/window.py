# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Unified search window hosting current-dictionary lookup and persisted-history search."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QTabWidget, QVBoxLayout, QWidget

from transbridge.application.tasks import OwnerRef
from transbridge.ui.foundation.components import ComponentKind, ComponentStyle
from transbridge.ui.tools.dictionary_lookup import CurrentDictionaryView
from transbridge.ui.windows_taskbar import clear_window_app_user_model_id, set_window_app_user_model_id

from .history_view import HistorySearchView


class HistorySearchWindow(QDialog):
    """Unified read-only search window with lazy history activation."""

    def __init__(
        self,
        index,
        tasks,
        owner: OwnerRef,
        parent: QWidget | None = None,
        *,
        app_context: object | None = None,
        initial_tab: str = "history",
        initial_query: str | None = None,
        dictionary_base_dir=None,
        taskbar_app_user_model_id: str | None = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self._owner = owner
        self._taskbar_app_user_model_id = taskbar_app_user_model_id
        self._taskbar_identity_applied = False
        self._dictionary_view: CurrentDictionaryView | None = None
        self._history_view = HistorySearchView(index, tasks, owner, self)
        self.tabs: QTabWidget | None = None

        self.setAccessibleName("词典与历史搜索")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(1180, 760)
        self.setMinimumSize(760, 560)

        root = QVBoxLayout(self)
        if app_context is not None or dictionary_base_dir is not None:
            self.setWindowTitle("词典与历史搜索")
            self.tabs = QTabWidget(self)
            self._dictionary_view = CurrentDictionaryView(app_context, self.tabs, base_dir=dictionary_base_dir)
            self.tabs.addTab(self._dictionary_view, "当前词典")
            self.tabs.addTab(self._history_view, "全部历史与术语")
            self.tabs.currentChanged.connect(self._on_tab_changed)
            root.addWidget(self.tabs, 1)
        else:
            self.setWindowTitle("历史翻译与术语搜索")
            root.addWidget(self._history_view, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        close_button = QPushButton("关闭", self)
        close_button.setAutoDefault(False)
        ComponentStyle.apply_static(close_button, ComponentKind.BUTTON)
        close_button.clicked.connect(self.close)
        footer.addWidget(close_button)
        root.addLayout(footer)

        self._prepare_taskbar_identity()
        self.show_tab(initial_tab, initial_query)

    def show_tab(self, tab: str, query: str | None = None) -> None:
        if self.tabs is not None and self._dictionary_view is not None:
            index = 0 if tab == "dictionary" else 1
            self.tabs.setCurrentIndex(index)
            if index == 0:
                self._dictionary_view.focus_query(query)
            else:
                self._history_view.activate(query)
            return
        self._history_view.activate(query)

    def refresh_dictionary(self) -> None:
        if self._dictionary_view is not None:
            self._dictionary_view.refresh_scope()

    def _on_tab_changed(self, index: int) -> None:
        if self.tabs is None:
            return
        if self.tabs.widget(index) is self._history_view:
            self._history_view.activate()
        elif self._dictionary_view is not None:
            self._dictionary_view.focus_query()

    # Forwarding properties and delegates keep legacy test and caller contracts intact.
    @property
    def search_edit(self):
        return self._history_view.search_edit

    @property
    def scope_combo(self):
        return self._history_view.scope_combo

    @property
    def kind_combo(self):
        return self._history_view.kind_combo

    @property
    def refresh_button(self):
        return self._history_view.refresh_button

    @property
    def results(self):
        return self._history_view.results

    @property
    def sources(self):
        return self._history_view.sources

    @property
    def status_label(self):
        return self._history_view.status_label

    @property
    def diagnostics_button(self):
        return self._history_view.diagnostics_button

    @property
    def copy_button(self):
        return self._history_view.copy_button

    @property
    def _generation(self) -> int:
        return self._history_view._generation

    @_generation.setter
    def _generation(self, value: int) -> None:
        self._history_view._generation = value

    @property
    def _pool(self):
        return self._history_view._pool

    @_pool.setter
    def _pool(self, value) -> None:
        self._history_view._pool = value

    def copy_translation(self) -> None:
        self._history_view.copy_translation()

    def refresh_index(self) -> None:
        self._history_view.refresh_index()

    def _start_query(self) -> None:
        self._history_view._start_query()

    def _schedule_query(self) -> None:
        self._history_view._schedule_query()

    def _accept_query(self, generation: int, page) -> None:
        self._history_view._accept_query(generation, page)

    def _reject_query(self, generation: int, error: object) -> None:
        self._history_view._reject_query(generation, error)

    def _finish_snapshot(self, snapshot) -> None:
        self._history_view._finish_snapshot(snapshot)

    def _prepare_taskbar_identity(self) -> None:
        if self._taskbar_identity_applied or not self._taskbar_app_user_model_id:
            return
        self._taskbar_identity_applied = set_window_app_user_model_id(self, self._taskbar_app_user_model_id)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._prepare_taskbar_identity()
        super().showEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        if self._dictionary_view is not None:
            self._dictionary_view.close_view()
        self._history_view.close_view()
        if self._taskbar_identity_applied:
            clear_window_app_user_model_id(self)
            self._taskbar_identity_applied = False
        super().closeEvent(event)


__all__ = ["HistorySearchWindow"]
