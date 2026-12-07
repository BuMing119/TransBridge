# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Application-scoped Qt signals synchronizing dictionary preferences, main libraries, and search views."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication


class DictionaryEvents(QObject):
    preferences_changed = pyqtSignal()
    libraries_changed = pyqtSignal()


_FALLBACK_EVENTS: DictionaryEvents | None = None


def dictionary_events() -> DictionaryEvents:
    global _FALLBACK_EVENTS
    app = QApplication.instance()
    if app is None:
        if _FALLBACK_EVENTS is None:
            _FALLBACK_EVENTS = DictionaryEvents()
        return _FALLBACK_EVENTS
    events = getattr(app, "_tb_dictionary_events", None)
    if events is None:
        events = DictionaryEvents(app)
        app._tb_dictionary_events = events
    return events


__all__ = ["DictionaryEvents", "dictionary_events"]
