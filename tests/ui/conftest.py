"""Test-owned Qt windows and isolated alignment-consent preferences."""

import pytest


@pytest.fixture
def own_window(request):
    """Release a test's window tree even if the test fails or Qt only hides it on close."""
    from PyQt6 import sip
    from PyQt6.QtCore import QCoreApplication, QEvent

    def register(window):
        def release():
            if not sip.isdeleted(window):
                window.deleteLater()
                QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)
                assert sip.isdeleted(window)

        request.addfinalizer(release)
        return window

    return register


class _AlignmentSettings:
    def __init__(self):
        self.values = {"remember": True, "enabled": False}

    def value(self, key, default=None, *, type=None):
        value = self.values.get(key, default)
        return value if type is None else type(value)

    def setValue(self, key, value):  # noqa: N802 - QSettings API
        self.values[key] = value

    def remove(self, key):
        self.values.pop(key, None)

    def sync(self):
        pass


@pytest.fixture(autouse=True)
def isolated_alignment_consent(monkeypatch):
    from PyQt6.QtWidgets import QApplication

    from transbridge.ui.workbench import alignment_consent

    app = QApplication.instance() or QApplication([])
    service = alignment_consent.AlignmentConsent(app, settings=_AlignmentSettings())
    monkeypatch.setattr(alignment_consent, "get_alignment_consent", lambda: service)
    monkeypatch.setattr(app, alignment_consent._APP_ATTRIBUTE, service, raising=False)
    yield service
    service.deleteLater()
