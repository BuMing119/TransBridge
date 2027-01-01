# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from PyQt6.QtCore import QObject, QTimer


class AutoSaveManager(QObject):
    """Manage periodic/debounced saves without owning project state."""

    def __init__(self, host, parent=None, *, debounce_ms: int = 10_000) -> None:
        super().__init__(parent)
        self._host = host
        self._debounce_ms = debounce_ms
        self._stopped = False
        self._failed_identity = None
        self._result_reported = False
        self._interval_timer = QTimer(self)
        self._interval_timer.timeout.connect(self.trigger_debounce)
        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(self._auto_save)
        for name in ("project_changed", "variant_changed"):
            signal = getattr(host.context, name, None)
            if signal is not None:
                signal.connect(self.trigger_debounce)

    def _identity(self):
        context = self._host.context
        return (
            getattr(context, "active_project_id", None),
            getattr(context, "active_variant_id", None),
        )

    def record_save_result(self, succeeded: bool) -> None:
        """Pause failed saves until an explicit successful save or a context switch."""
        self._result_reported = True
        self._failed_identity = None if succeeded else self._identity()
        self.trigger_debounce()

    def save_failed(self) -> bool:
        """Report a pause caused by a failed save for this Project and Variant."""
        return self._failed_identity == self._identity()

    def start(self, interval_minutes: int = 5) -> None:
        self._stopped = False
        self._interval_timer.start(interval_minutes * 60_000)

    def stop(self) -> None:
        self._stopped = True
        self._interval_timer.stop()
        self._debounce_timer.stop()

    def trigger_debounce(self) -> None:
        if self._stopped:
            return
        context = self._host.context
        if not context.dirty or self.save_failed():
            self._debounce_timer.stop()
            return
        self._failed_identity = None
        self._debounce_timer.start(self._debounce_ms)

    def _auto_save(self) -> None:
        if self._stopped or self.save_failed():
            return
        context = self._host.context
        if not context.dirty:
            return
        self._result_reported = False
        accepted = self._host.save_current_project_async(
            automatic=True,
            on_finished=self._on_auto_save_finished,
        )
        if not accepted and context.dirty:
            self._debounce_timer.start(self._debounce_ms)

    def _on_auto_save_finished(self, saved: bool) -> None:
        if not self._result_reported:
            self.record_save_result(saved)
        self.trigger_debounce()
