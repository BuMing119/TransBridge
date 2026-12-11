"""Conversation scope notices distinguish mismatches from previews and loading."""

from types import SimpleNamespace

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget
import pytest

from tests.ui.tools.smart_assistant.test_theme_migration import _snapshot
from transbridge.application.contracts import RequestContext
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.qt_palette import qcolor
from transbridge.ui.tools.smart_assistant.session_workspace import SessionWorkspace
from transbridge.ui.tools.smart_assistant.theme_support import SmartAssistantTheme


class _Context(QObject):
    project_installed = pyqtSignal()
    project_changed = pyqtSignal()
    project_editability_changed = pyqtSignal()
    variant_changed = pyqtSignal(str)

    active_version_identity = ("project-a", "variant-a")
    project_opening = False
    project_view_failed = False
    authoritative_projection_diverged = False


@pytest.fixture
def scope():
    app = QApplication.instance() or QApplication([])
    panel = QWidget()
    panel._theme = SmartAssistantTheme(_snapshot(ThemeScheme.LIGHT, 1))
    sessions = SimpleNamespace(
        closed=False,
        commands=None,
        runtime_context=RequestContext("owner"),
        values={"session_id": "session-a", "project_id": "project-a", "variant_id": "variant-a"},
        preview=True,
        loading=False,
    )
    context = _Context()
    workspace = SessionWorkspace(
        panel,
        context,
        sessions=sessions,
        navigation={},
        theme=panel._theme,
        request_activity=lambda: getattr(sessions, "activity", None),
    )
    sessions.refresh = workspace.refresh_banner
    yield workspace
    workspace.close()
    workspace.banner.close()
    workspace.banner.deleteLater()
    panel.deleteLater()
    app.processEvents()


def test_close_detaches_workbench_changes_even_before_widget_destruction(scope):
    scope.close()
    scope.close()
    scope.context.project_opening = True
    scope.context.project_changed.emit()
    assert scope.banner.isHidden()


@pytest.mark.parametrize("preview", [True, False])
def test_matching_conversation_has_no_switch_notice_and_keeps_activation_state(scope, preview):
    scope.sessions.preview = preview
    scope.refresh_banner()
    assert scope.banner.isHidden()
    assert scope.banner.text() == ""
    assert scope.sessions.preview is preview
    assert scope.ready() is not preview


@pytest.mark.parametrize(
    ("project", "variant", "kind", "label", "switch"),
    [
        ("project-b", "variant-b", "other-project", "其他工程 · 仅浏览", "确认切换工程"),
        ("project-a", "variant-b", "other-variant", "其他版本 · 仅浏览", "确认切换版本"),
    ],
)
def test_project_and_variant_previews_have_distinct_scope_notices(scope, project, variant, kind, label, switch):
    scope.sessions.values.update(project_id=project, variant_id=variant)
    scope.refresh_banner()
    assert not scope.banner.isHidden()
    assert scope.banner.property("scopeState") == kind
    assert label in scope.banner.text()
    assert switch in scope.banner.text()
    assert scope.banner.accessibleDescription() == scope.banner.text()
    assert not scope.ready()


def test_returning_workbench_to_preview_scope_removes_switch_notice_without_resuming(scope):
    scope.sessions.values.update(project_id="project-b", variant_id="variant-b")
    scope.refresh_banner()
    assert not scope.banner.isHidden()
    scope.context.active_version_identity = ("project-b", "variant-b")
    scope.context.project_installed.emit()
    assert scope.banner.isHidden()
    assert scope.sessions.preview
    assert not scope.ready()


@pytest.fixture
def binding(scope):
    class Binding:
        active = True
        closed = False

        def __init__(self):
            self.transitions = []

        def set_active(self, active):
            self.active = active
            self.transitions.append(active)

    binding = Binding()
    scope.sessions.activity = binding
    scope.sessions.commands = object()
    scope.sessions.preview = False
    scope.panel.show()
    return binding


def test_same_scope_load_pauses_once_and_resumes_only_after_success(scope, binding):
    scope.context.project_opening = True
    scope.context.project_editability_changed.emit()
    scope.context.project_installed.emit()
    assert binding.transitions == [False]
    scope.context.project_opening = False
    scope.context.project_view_failed = True
    scope.context.project_editability_changed.emit()
    assert binding.transitions == [False]
    assert scope.banner.property("scopeState") == "workbench-pending"
    scope.context.project_view_failed = False
    scope.context.project_editability_changed.emit()
    scope.context.project_changed.emit()
    assert binding.transitions == [False, True]
    assert scope.banner.isHidden() and scope.ready()


@pytest.mark.parametrize("state", ["project", "variant", "preview", "hidden", "closed", "disposed", "inactive"])
def test_workbench_completion_preserves_other_reasons_for_inactivity(scope, binding, state):
    if state == "inactive":
        binding.set_active(False)
    scope.context.project_opening = True
    scope.context.project_editability_changed.emit()
    if state == "project":
        scope.context.active_version_identity = ("other", "variant-a")
    elif state == "variant":
        scope.context.active_version_identity = ("project-a", "other")
    elif state == "preview":
        scope.sessions.preview = True
    elif state == "hidden":
        scope.panel.hide()
        scope.set_panel_visible(False)
    elif state == "closed":
        binding.closed = True
    elif state == "disposed":
        scope.sessions.closed = True
    scope.context.project_opening = False
    scope.context.project_editability_changed.emit()
    assert binding.transitions == [False]


def test_reopening_hidden_panel_during_load_waits_for_workbench(scope, binding):
    scope.set_panel_visible(False)
    scope.context.project_opening = True
    scope.context.project_editability_changed.emit()
    scope.set_panel_visible(True)
    assert binding.transitions == [False]
    scope.context.project_opening = False
    scope.context.project_editability_changed.emit()
    assert binding.transitions == [False, True]


@pytest.mark.parametrize("other", [("other", "variant-a"), ("project-a", "other")])
def test_return_after_an_actual_scope_change_waits_for_explicit_execution(scope, binding, other):
    scope.context.project_opening = True
    scope.context.project_editability_changed.emit()
    scope.context.active_version_identity = other
    scope.context.project_installed.emit()
    scope.context.project_opening = False
    scope.context.project_editability_changed.emit()
    scope.context.active_version_identity = ("project-a", "variant-a")
    scope.context.project_installed.emit()
    assert binding.transitions == [False]
    assert scope.ready() and scope.ensure("发送", lambda: None)
    assert binding.transitions == [False, True]


@pytest.mark.parametrize("flag", ["project_opening", "project_view_failed", "authoritative_projection_diverged"])
def test_incomplete_workbench_never_claims_same_project_is_a_foreign_preview(scope, flag, monkeypatch):
    setattr(scope.context, flag, True)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, message: warnings.append((title, message)))
    monkeypatch.setattr(scope, "confirm_switch", lambda *_: pytest.fail("Must not offer a spurious switch"))
    scope.context.project_changed.emit()
    assert scope.banner.property("scopeState") == "workbench-pending"
    assert "确认切换" not in scope.banner.text()
    assert "其他工程" not in scope.banner.text()
    assert not scope.ensure("发送", lambda: pytest.fail("Workbench is not ready"))
    assert warnings and warnings[0][0] == "工作台尚未就绪"


def test_unbound_history_explains_read_only_state_without_promising_a_switch(scope):
    scope.sessions.values.update(project_id=None, variant_id=None)
    scope.refresh_banner()
    assert scope.banner.property("scopeState") == "unavailable"
    assert "仅供浏览" in scope.banner.text()
    assert "新建对话" in scope.banner.text()
    assert "切换" not in scope.banner.text()


def test_loading_and_switching_take_precedence_over_scope_mismatch(scope):
    scope.sessions.values.update(project_id="project-b", variant_id="variant-b")
    scope.sessions.loading = True
    scope.refresh_banner()
    assert scope.banner.property("scopeState") == "loading"
    scope.switching = True
    scope.refresh_banner()
    assert scope.banner.property("scopeState") == "switching"


def test_notice_refreshes_theme_without_changing_scope_or_visibility(scope):
    scope.sessions.values.update(project_id="project-b", variant_id="variant-b")
    scope.refresh_banner()
    previous = scope.banner.text()
    snapshot = _snapshot(ThemeScheme.DARK, 2)
    scope.apply_theme(SmartAssistantTheme(snapshot))
    assert scope.banner.text() == previous
    assert not scope.banner.isHidden()
    assert scope.sessions.preview
    assert scope.banner._surface.palette().color(QPalette.ColorRole.Base) == qcolor(
        snapshot.tokens.semantic.surface_alt
    )
    assert scope.banner._title.palette().color(QPalette.ColorRole.WindowText) == qcolor(snapshot.tokens.semantic.info)
    assert not scope.banner._icon.pixmap().isNull()


@pytest.mark.parametrize("scheme", [ThemeScheme.LIGHT, ThemeScheme.DARK])
def test_notice_renders_a_distinct_surface_after_show_and_resize(scope, scheme):
    scope.sessions.values.update(project_id="project-b", variant_id="variant-b")
    snapshot = _snapshot(scheme, 2)
    scope.apply_theme(SmartAssistantTheme(snapshot))
    scope.refresh_banner()
    scope.banner.resize(680, 80)
    QApplication.processEvents()
    pixels = scope.banner._surface.grab().toImage()
    assert pixels.pixelColor(pixels.width() // 2, 3) == qcolor(snapshot.tokens.semantic.surface_alt)
