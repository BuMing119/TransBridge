# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind terminology alignment availability and consent to the Workbench bar."""

import logging

from PyQt6.QtCore import QObject, QTimer

from transbridge.ui.project_rows import ProjectRowsCollection

from .terminology_alignment_worker import (
    AlignmentConsentRequired as AlignmentConsentRequired,
    AlignmentPreviewCall as AlignmentPreviewCall,
    LazyAlignmentService as LazyAlignmentService,
    PreviewAlignmentCancellation as PreviewAlignmentCancellation,
)
from .terminology_preview import profile_snapshot_key

logger = logging.getLogger(__name__)


def freeze_alignment_scope(ctx):
    """Capture every source, retaining lazy revision-bound reads outside the GUI thread."""
    resident, deferred = [], []
    for slot in ctx.slots.values():
        collection = slot.collection
        if isinstance(collection, ProjectRowsCollection):
            # query_rows fixes the token and immutable edit-overlay reference now.
            # Its database iterator is consumed only by the alignment worker.
            deferred.append((entry for entry, _key, _labels in collection.query_rows()))
        else:
            resident.extend(collection)
    return tuple(resident), tuple(deferred)


class AlignmentBarBinding(QObject):
    """Inspect stable inputs automatically and request consent only on model misses."""

    def __init__(self, bar, preview, *, scope=None, context_identity=None, consent=None, delay_ms=300):
        super().__init__(bar)
        from .alignment_consent import get_alignment_consent

        self._bar, self._preview = bar, preview
        self._state = None
        self._scope = scope
        self._context_identity = context_identity or (lambda: None)
        self._consent = consent if consent is not None else get_alignment_consent()
        self._attempted = []
        self._scheduled_key = None
        self._notice = ""
        self._notice_key = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self._automatic)
        self._consent.changed.connect(self.render)
        bar.alignment_requested.connect(self._activate)
        if preview is not None:
            preview.changed.connect(self.render)
            preview.alignment_status_changed.connect(self.render)
            preview.alignment_consent_required.connect(self._request_consent)

    def _request_consent(self):
        if self._ready() and not self._consent.decided:
            self._consent.request(self._bar.window())

    def set_state(self, state):
        self._state = state
        self.render()

    def _activate(self):
        if self._preview is None:
            return
        if self._preview.alignment_running:
            self._preview.cancel_alignment()
        elif self._consent.enabled and self._ready() and self._key() in self._attempted:
            self._launch(retry=True)

    def _ready(self):
        return bool(
            (
                not self._consent.decided
                or self._consent.enabled
                or (self._preview is not None and self._preview.cache_available)
            )
            and self._state is not None
            and self._state.enabled
            and self._state.is_preview
            and self._preview is not None
            and not self._preview.pending
            and not self._preview.error
        )

    def _key(self):
        return (
            self._context_identity(),
            profile_snapshot_key(
                self._state.selected_revision, self._state.base_snapshot, self._state.applied_revision
            ),
            self._consent.enabled,
            self._consent.decided,
        )

    def _automatic(self):
        if self._ready() and self._key() not in self._attempted:
            self._launch(retry=False)

    def _launch(self, *, retry):
        key = self._key()
        if key not in self._attempted:
            self._attempted.append(key)
        self._notice = ""
        try:
            resident, deferred = (None, ()) if self._scope is None else self._scope()
            started = self._preview.start_alignment(
                entries=resident,
                deferred=deferred,
                retry_uncertain=retry,
                allow_model=self._consent.enabled or not self._consent.decided,
                require_consent=not self._consent.decided,
            )
            if not started:
                self._attempted.remove(key)
                return  # Await a real input/state change; do not poll an empty scope.
        except Exception:  # noqa: BLE001 - report capture failure once; never loop automatic requests
            logger.warning("Cannot capture automatic terminology alignment input", exc_info=True)
            self._notice_key = key
            self._notice = "自动定位未开始，请核对当前工程的词条。"
        self.render()

    def render(self):
        state, preview = self._state, self._preview
        running = preview is not None and preview.alignment_running
        if running and preview.alignment_uses_model and self._consent.decided and not self._consent.enabled:
            preview.cancel_alignment()
            return
        ready = self._ready()
        attempted = state is not None and self._key() in self._attempted
        self._bar.alignment_button.setText("取消定位" if running else "重新定位")
        retry_available = ready and attempted and self._consent.enabled
        self._bar.alignment_button.setVisible(running or retry_available)
        self._bar.alignment_button.setEnabled(running or retry_available)
        if ready and not attempted:
            key = self._key()
            if not self._timer.isActive() or self._scheduled_key != key:
                self._scheduled_key = key
                self._timer.start()
        else:
            self._scheduled_key = None
            self._timer.stop()
        message = "" if preview is None else preview.alignment_message
        notice = self._notice if ready and self._notice_key == self._key() else ""
        self._bar.set_alignment_detail(notice or message)
