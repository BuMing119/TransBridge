"""Verify the live palette and layout of Workbench progress and form separators."""

from types import SimpleNamespace

from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget
import pytest

from tests.ui.responsive_layout_support import apply_layout_font, settle_layout, themed_layout_app as themed_layout_app
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.ui import context as context_module
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.workbench._parse_config_dialog import ParseConfigDialog
from transbridge.ui.workbench._project_bar import ProjectBar
from transbridge.ui.workbench.filters_view import FiltersView
from transbridge.ui.workbench.open_file_dialog import OpenFileDialog
from transbridge.ui.workbench.progress_view import ProgressView
from transbridge.ui.workbench.step1 import Step1SourceWidget


@pytest.fixture
def theme_service(layout_app):
    prefs = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=ThemeMode.LIGHT, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), prefs)
    service.start()
    yield service
    service.close()


def test_hidden_workbench_retains_custom_theme_roles_on_first_show(layout_app, theme_service, own_window):
    theme = ThemeView(theme_service)
    signal = SimpleNamespace(connect=lambda callback: None)
    context = SimpleNamespace(
        workspace_changed=signal,
        project_changed=signal,
        variant_changed=signal,
        active_project_id="project",
        active_variant_id="variant",
        project_name="Project",
        project_sources=(),
        project_variants=({"id": "variant", "name": "Version"},),
        uses_authoritative_projection=True,
        dirty=False,
    )
    host = own_window(QWidget())
    layout = QVBoxLayout(host)
    bar = ProjectBar(context, theme_view=theme)
    filters = FiltersView(on_changed=lambda: None, on_manage_labels=lambda: None, theme_view=theme)
    layout.addWidget(bar)
    layout.addWidget(filters)
    filters.set_content_visible(True)
    filters.filter_button.setChecked(True)
    filters.advanced_button.setChecked(True)
    filters.build_labels(
        [TranslationEntry("one", "one", "Hello", "", 0, "NPC_:FULL")],
        {"review": {"name": "Review", "color": "#ffffff"}},
        {"one": {"review"}},
    )
    try:
        host.show()
        settle_layout(layout_app)
        host.hide()
        result = theme_service.set_preference(ThemePreference(ThemeMode.DARK), persist=False)
        host.show()
        settle_layout(layout_app)
        expected = theme.domain_brushes(result.snapshot).report("info").foreground.color()
        assert bar._project_label.palette().windowText().color() == expected
        (button,) = filters._label_buttons
        assert button.isVisible() and button.palette().buttonText().color().name() == "#ffffff"
    finally:
        theme.close()


def test_progress_retains_its_slot_for_busy_determinate_and_hidden_states(layout_app, theme_service):
    host = QWidget()
    host.resize(390, 240)
    layout = QVBoxLayout(host)
    progress = ProgressView(host)
    layout.addWidget(progress)
    anchor = QLabel("下一项", host)
    layout.addWidget(anchor)
    layout.addStretch()
    long_message = "正在读取来源并检查翻译记录。" * 24 + "最终批次"
    try:
        host.show()
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
            snapshot = theme_service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False).snapshot
            apply_layout_font(host, snapshot, 14)
            settle_layout(layout_app)
            before = anchor.y()
            progress.show_progress(0, long_message)
            settle_layout(layout_app)
            assert progress.bar.minimum() == progress.bar.maximum() == 0
            assert progress.bar.property("tbComponentKind") == "progress"
            assert progress.label.font().pointSize() == 14
            assert progress.bar.height() >= progress.bar.fontMetrics().height()
            assert progress.label.text() != long_message
            assert progress.label.toolTip() == progress.label.accessibleDescription() == long_message
            assert anchor.y() == before
            progress.update_progress(3, 5, "已完成 3 项")
            settle_layout(layout_app)
            assert progress.bar.value() == 3 and progress.bar.text() == "60%"
            assert anchor.y() == before
            progress.update_progress(0, 0, "正在处理未知数量")
            assert progress.bar.maximum() == 0 and not progress.bar.text()
            progress.hide_progress()
            settle_layout(layout_app)
            assert progress.isHidden() and anchor.y() == before
            assert not progress.label.toolTip() and not progress.label.accessibleDescription()
    finally:
        host.close()


def test_active_and_compatibility_form_separators_use_the_live_palette(layout_app, theme_service, monkeypatch):
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token=""))
    forms = (
        OpenFileDialog(),
        ParseConfigDialog(),
        ParseConfigDialog("migrate"),
        Step1SourceWidget(context_module.AppContext()),
    )
    try:
        for form in forms:
            form.show()
        for mode in (ThemeMode.LIGHT, ThemeMode.DARK):
            snapshot = theme_service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False).snapshot
            settle_layout(layout_app)
            for form in forms:
                (line,) = form.findChildren(QFrame, "tbSeparator")
                assert line.height() == 1 and line.width() > 100 and line.isVisible()
                assert line.frameShape() == QFrame.Shape.NoFrame
                image = line.grab().toImage()
                assert image.pixelColor(image.width() // 2, 0) == snapshot.palette.color(QPalette.ColorRole.Mid)
    finally:
        for form in forms:
            form.close()
