# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Unified search window hosting current-dictionary lookup and persisted-history search."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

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
        dual_view = app_context is not None or dictionary_base_dir is not None
        self._history_view = HistorySearchView(index, tasks, owner, self, show_footer=False)
        self.tabs: QStackedWidget | None = None
        self._mode_group: QButtonGroup | None = None
        self._scope_badge: QLabel | None = None
        self._footer_stack: QStackedWidget | None = None
        self._tab_shortcuts: list[QShortcut] = []

        self.setAccessibleName("词典与历史搜索")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(1180, 760)
        self.setMinimumSize(760, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        if dual_view:
            self.setWindowTitle("词典与历史搜索")
            header = QFrame(self)
            header.setObjectName("tbDialogHeaderBar")
            header_layout = QHBoxLayout(header)
            header_layout.setContentsMargins(16, 10, 16, 10)
            header_layout.setSpacing(12)

            switcher = QFrame(header)
            switcher.setObjectName("shellModeSelector")
            sw_layout = QHBoxLayout(switcher)
            sw_layout.setContentsMargins(3, 3, 3, 3)
            sw_layout.setSpacing(2)
            self._mode_group = QButtonGroup(switcher)
            for idx, label in ((0, "当前词典"), (1, "全部历史与术语")):
                btn = QPushButton(label, switcher)
                btn.setCheckable(True)
                btn.setAutoDefault(False)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                self._mode_group.addButton(btn, idx)
                sw_layout.addWidget(btn)
            header_layout.addWidget(switcher)
            header_layout.addStretch(1)

            self._scope_badge = QLabel("", header)
            self._scope_badge.setProperty("tbCountBadge", True)
            self._scope_badge.setVisible(False)
            header_layout.addWidget(self._scope_badge)
            root.addWidget(header)

            self.tabs = QStackedWidget(self)
            self._dictionary_view = CurrentDictionaryView(
                app_context, self.tabs, base_dir=dictionary_base_dir, show_footer=False
            )
            self.tabs.addWidget(self._dictionary_view)
            self.tabs.addWidget(self._history_view)
            self._dictionary_view.scope_changed.connect(self._update_scope_badge)
            self._update_scope_badge(self._dictionary_view.current_scope_text)
            self._mode_group.idClicked.connect(self.tabs.setCurrentIndex)
            self.tabs.currentChanged.connect(self._on_tab_changed)
            self._install_tab_shortcuts()
            root.addWidget(self.tabs, 1)
        else:
            self.setWindowTitle("历史翻译与术语搜索")
            root.addWidget(self._history_view, 1)

        footer = QFrame(self)
        footer.setObjectName("tbDialogFooterBar")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(16, 10, 16, 10)
        footer_layout.setSpacing(8)
        if dual_view and self._dictionary_view is not None:
            self._footer_stack = QStackedWidget(footer)
            self._footer_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            dict_bar = QWidget(self._footer_stack)
            dict_layout = QHBoxLayout(dict_bar)
            dict_layout.setContentsMargins(0, 0, 0, 0)
            dict_layout.setSpacing(8)
            dict_layout.addWidget(self._dictionary_view._status, 1)
            dict_layout.addWidget(self._dictionary_view._copy_btn)
            self._footer_stack.addWidget(dict_bar)

            hist_bar = QWidget(self._footer_stack)
            hist_layout = QHBoxLayout(hist_bar)
            hist_layout.setContentsMargins(0, 0, 0, 0)
            hist_layout.setSpacing(8)
            hist_layout.addWidget(self._history_view.status_label, 1)
            hist_layout.addWidget(self._history_view.diagnostics_button)
            hist_layout.addWidget(self._history_view.copy_button)
            self._footer_stack.addWidget(hist_bar)
            footer_layout.addWidget(self._footer_stack, 1)
        else:
            footer_layout.addWidget(self._history_view.status_label, 1)
            footer_layout.addWidget(self._history_view.diagnostics_button)
            footer_layout.addWidget(self._history_view.copy_button)

        close_button = QPushButton("关闭", footer)
        close_button.setAutoDefault(False)
        ComponentStyle.apply_static(close_button, ComponentKind.BUTTON)
        close_button.clicked.connect(self.close)
        footer_layout.addWidget(close_button)
        root.addWidget(footer)

        self._prepare_taskbar_identity()
        self.show_tab(initial_tab, initial_query)

    def show_tab(self, tab: str, query: str | None = None) -> None:
        if self.tabs is not None and self._dictionary_view is not None:
            index = 0 if tab == "dictionary" else 1
            self.tabs.setCurrentIndex(index)
            self._sync_tab_chrome(index)
            if index == 0:
                self._dictionary_view.focus_query(query)
            else:
                self._history_view.activate(query)
            return
        self._history_view.activate(query)

    def refresh_dictionary(self) -> None:
        if self._dictionary_view is not None:
            self._dictionary_view.refresh_scope()

    def _install_tab_shortcuts(self) -> None:
        self._register_shortcut_group(
            (QKeySequence("Ctrl+Tab"), QKeySequence(QKeySequence.StandardKey.NextChild)),
            lambda: self._step_tab(1),
        )
        self._register_shortcut_group(
            (
                QKeySequence("Ctrl+Shift+Tab"),
                QKeySequence("Ctrl+Shift+Backtab"),
                QKeySequence(QKeySequence.StandardKey.PreviousChild),
            ),
            lambda: self._step_tab(-1),
        )

    def _register_shortcut_group(self, sequences: tuple[QKeySequence, ...], slot) -> None:
        seen: set[str] = set()
        for sequence in sequences:
            key = sequence.toString()
            if not key or key in seen:
                continue
            seen.add(key)
            shortcut = QShortcut(sequence, self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(slot)
            self._tab_shortcuts.append(shortcut)

    def _step_tab(self, delta: int) -> None:
        if self.tabs is None or self.tabs.count() < 2:
            return
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + delta) % self.tabs.count())

    def _update_scope_badge(self, text: str) -> None:
        if self._scope_badge is None:
            return
        self._scope_badge.setText(text)
        on_dict = self.tabs is not None and self.tabs.currentIndex() == 0
        self._scope_badge.setVisible(on_dict and bool(text))

    def _sync_tab_chrome(self, index: int) -> None:
        if self._mode_group is not None and (button := self._mode_group.button(index)) is not None:
            button.setChecked(True)
        if self._footer_stack is not None:
            self._footer_stack.setCurrentIndex(index)
        if self._scope_badge is not None:
            self._scope_badge.setVisible(index == 0 and bool(self._scope_badge.text()))

    def _on_tab_changed(self, index: int) -> None:
        if self.tabs is None:
            return
        self._sync_tab_chrome(index)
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
