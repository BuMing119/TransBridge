"""Verify the independently exported configuration window with a local worker."""

from types import SimpleNamespace

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QGroupBox, QLabel, QLineEdit
import pytest

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemeService
from transbridge.ui.paratranz import ConfigDialog, config_dialog


class _Config:
    token = ""
    timeout = 15
    user_id = None

    def update_token(self, value):
        self.token = value

    def update_timeout(self, value):
        self.timeout = value

    def save_to_file(self):
        self.saved = True


class _Worker(QObject):
    result = pyqtSignal(object)
    error = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, _call, *, route_http_errors):
        super().__init__()
        assert not route_http_errors

    def start(self):
        pass


@pytest.mark.parametrize("mode", [ThemeMode.LIGHT, ThemeMode.DARK])
def test_legacy_config_wraps_help_and_keeps_token_private_during_retry(layout_app, monkeypatch, mode):
    monkeypatch.setattr(config_dialog, "ApiWorker", _Worker)
    prefs = SimpleNamespace(load=lambda: SimpleNamespace(theme_mode=mode, theme_id=DEFAULT_THEME_ID, diagnostics=()))
    service = ThemeService(layout_app, create_builtin_registry(), prefs)
    service.start()
    initial = _Config()
    context = SimpleNamespace(config=initial)
    dialog = ConfigDialog(context)
    try:
        apply_layout_font(dialog, service.snapshot(), 14)
        dialog.resize(380, 420)
        dialog.show()
        settle_layout(layout_app)
        link = next(label for label in dialog.findChildren(QLabel) if label.openExternalLinks())
        assert link.wordWrap() and link.font().pointSizeF() == 14
        assert (
            dialog.width() == 380 and link.height() >= link.heightForWidth(link.width()) > link.fontMetrics().height()
        )
        assert dialog.findChild(QGroupBox).property("tbParaTranzCard")
        assert dialog._token_input.echoMode() == QLineEdit.EchoMode.Password
        assert all(w.property("tbComponentKind") == "input" for w in (dialog._token_input, dialog._timeout_spin))
        assert dialog._progress.property("tbComponentKind") == "progress"
        assert dialog._verify_btn.isDefault() and dialog._verify_btn.property("tbSemanticState") == "primary"
        assert dialog._cancel_btn.property("tbComponentKind") == "button"
        dialog._verify_btn.click()
        assert dialog._status_lbl.property("tbSemanticState") == "warning"

        token = "local-test-token-123"
        dialog._token_input.setText(token)
        dialog._verify_btn.click()
        first = dialog._verify_worker
        assert dialog._progress.isVisible()
        assert all(not w.isEnabled() for w in (dialog._token_input, dialog._timeout_spin, dialog._cancel_btn))
        dialog._verify_and_save()
        assert dialog._verify_worker is first
        first.error.emit(f"无效凭据 {token}")
        first.finished.emit()
        assert dialog._status_lbl.property("tbSemanticState") == "error"
        assert token not in dialog._status_lbl.text() == dialog._status_lbl.accessibleDescription()
        assert dialog._status_lbl.textFormat() == Qt.TextFormat.PlainText
        assert context.config is initial and not initial.token and dialog._verify_btn.isEnabled()

        saved = []
        dialog.config_saved.connect(saved.append)
        dialog._verify_btn.click()
        dialog._verify_worker.result.emit((7, "<local user>"))
        dialog._verify_worker.finished.emit()
        assert saved == [context.config] and context.config.token == token and context.config.saved
        assert dialog.result() == QDialog.DialogCode.Accepted and initial.token == ""
    finally:
        dialog.close()
        dialog.deleteLater()
        service.close()
