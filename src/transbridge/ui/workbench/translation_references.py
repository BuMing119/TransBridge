# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reference-file selections shared by the two modes of a desktop window."""

from PyQt6.QtCore import QObject, pyqtSignal


class TranslationReferences(QObject):
    changed = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self._selected = {}

    @staticmethod
    def identity(context):
        version = getattr(context, "active_version_identity", None)
        slot = context.active_slot
        if version and slot is not None:
            return (*version, slot.source_id or context.active_key)
        return None

    def get(self, identity):
        return self._selected.get(identity, ("", None))

    def select(self, identity, path, format_hint) -> None:
        if identity and path and self.get(identity) != (path, format_hint):
            self._selected[identity] = (path, format_hint)
            self.changed.emit()

    def prefill(self, identity, dialog) -> None:
        path, hint = self.get(identity)
        if path:
            dialog.source_input.setText(path)
            dialog.format_combo.setCurrentIndex(max(0, dialog.format_combo.findData(hint)))
