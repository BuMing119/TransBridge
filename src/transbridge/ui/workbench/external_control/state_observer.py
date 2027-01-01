# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Synchronous revocation on ownership changes and a monotonic Qt view revision."""

from collections.abc import Callable

from PyQt6.QtCore import QEvent, QObject, pyqtSignal


class StateObserver(QObject):
    closing = pyqtSignal()

    def __init__(self, context, preview):
        super().__init__(preview)
        self._context = context
        self._surface = surface = preview.workbench_surface
        self._version = 1
        self._intent = 1
        self._scope = surface.paging.result_scope
        selection = surface.table.selectionModel()
        filters = surface.filters_view
        for signal in (
            selection.selectionChanged,
            selection.currentChanged,
            surface.table.scope_sort_requested,
            context.filter_changed,
            filters.search_all.textChanged,
            filters.search_key.textChanged,
            filters.search_original.textChanged,
            filters.search_translation.textChanged,
        ):
            signal.connect(self._intent_changed)
        surface.table.model().modelReset.connect(self._changed)
        surface.paging.page_ready.connect(self._result_changed)
        context.collection_changed.connect(self._result_changed)
        preview.installEventFilter(self)
        preview.destroyed.connect(self.closing)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.Close:
            self.closing.emit()
        return super().eventFilter(watched, event)

    def _changed(self):
        self._version += 1

    def _intent_changed(self):
        self._intent += 1
        self._changed()

    def _result_changed(self):
        scope = self._surface.paging.result_scope
        if scope is not self._scope:
            self._scope = scope
            self._changed()

    def view_revision(self) -> int:
        return self._version

    def intent_revision(self) -> int:
        """Ignore publication of the query already requested by the caller."""
        return self._intent

    def observe(self, binding: Callable, revoke: Callable[[], None]) -> Callable[[], None]:
        """Do not debounce revocation. A switch away and back invalidates the grant."""
        expected = binding()
        context = self._context
        connections = []

        def detach():
            while connections:
                QObject.disconnect(connections.pop())

        def expire():
            detach()
            revoke()

        def verify():
            if binding() != expected:
                expire()

        for signal in (
            context.project_editability_changed,
            context.project_installed,
            context.project_changed,
            context.variant_changed,
            context.collection_changed,
            context.collection_list_changed,
        ):
            connections.append(signal.connect(verify))
        connections.append(self.closing.connect(expire))
        return detach
