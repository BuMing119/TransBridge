# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Check real Qt ownership after all function-scoped finalizers have run."""

from PyQt6 import sip
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QWidget
import pytest


@pytest.fixture(scope="module")
def observed_windows():
    app = QApplication.instance() or QApplication([])
    shared = QWidget()
    created = []
    try:
        # Keep strong references so Python garbage collection cannot make
        # a missing DeferredDelete delivery appear to pass.
        yield created
        assert not sip.isdeleted(shared)
        assert all(sip.isdeleted(widget) for widget in created)
    finally:
        for widget in [*created, shared]:
            if not sip.isdeleted(widget):
                widget.deleteLater()
                app.sendPostedEvents(widget, QEvent.Type.DeferredDelete)


def test_cleanup_releases_new_window_trees_and_preserves_shared_windows(observed_windows):
    hidden = QWidget()
    child = QWidget(hidden)
    queued = QWidget()
    observed_windows.extend((hidden, child, queued))
    hidden.close()
    queued.deleteLater()
    assert not any(sip.isdeleted(widget) for widget in observed_windows)
