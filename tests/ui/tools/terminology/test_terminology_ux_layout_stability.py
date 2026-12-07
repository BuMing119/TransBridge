"""Content-first UX, visual consistency, and zero-layout-shift tests for TerminologyWindow."""

from __future__ import annotations

from types import SimpleNamespace

from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import QApplication, QFrame, QScrollArea
import pytest

from tests.ui.responsive_layout_support import settle_layout, themed_layout_app as themed_layout_app
from transbridge.application.contracts import RequestContext
from transbridge.application.tasks import JobState
from transbridge.application.terminology.workloads import TerminologyWorkloadType
from transbridge.config.ui_preferences import DEFAULT_THEME_ID, ThemeMode
from transbridge.ui.foundation.builtins import create_builtin_registry
from transbridge.ui.foundation.components.elided_combo_box import ElidedComboBox
from transbridge.ui.foundation.theme_service import ThemeApplyStatus, ThemePreference, ThemeScheme, ThemeService
from transbridge.ui.tools.terminology.asset_snapshot import WorkbenchAssets
from transbridge.ui.tools.terminology.presenter import TerminologyPresenter, TerminologyUiServices
from transbridge.ui.tools.terminology.task_adapter import TerminologyTaskViewState
from transbridge.ui.tools.terminology.task_dialog import TerminologyTaskDialog
from transbridge.ui.tools.terminology.view_models import TerminologyArea, TerminologyPreflightViewState
from transbridge.ui.tools.terminology.window import TerminologyWindow

_APP = QApplication.instance() or QApplication([])


def _assets(*, draft=False, version=False, review=0, conflicts=0):
    return WorkbenchAssets(
        draft=SimpleNamespace(decisions=()) if draft else None,
        version_ref=SimpleNamespace(version_id="v1") if version else None,
        build=SimpleNamespace(completeness="full", freshness="current"),
        review_counts=SimpleNamespace(review_required_terms=review, unresolved_conflicts=conflicts),
    )


def _window(*, preflight_result=None):
    calls = []

    class Inputs:
        @staticmethod
        def capture_build_input(context, *, config):
            calls.append(config)
            return preflight_result

    services = TerminologyUiServices(build_inputs=Inputs() if preflight_result is not None else None)
    return (
        TerminologyWindow(
            TerminologyPresenter(
                services,
                RequestContext(
                    "operator",
                    project_id="project",
                    variant_id="variant",
                    metadata=(("project_name", "测试项目"), ("variant_name", "默认版本")),
                ),
            )
        ),
        calls,
    )


def _close_window(window: TerminologyWindow) -> None:
    window.close()
    window._actions._pool.waitForDone(3000)
    _APP.processEvents()


def _landmark_tops(window: TerminologyWindow) -> tuple[int, ...]:
    terms = window.terms_view
    return tuple(
        widget.mapTo(window, QPoint()).y()
        for widget in (
            window.schemes_view,
            terms.workflow,
            terms.pages.parentWidget(),
            window.operation_notice,
        )
    )


@pytest.mark.parametrize("mode", [ThemeMode.LIGHT, ThemeMode.DARK])
@pytest.mark.parametrize("width,height", [(920, 620), (1180, 760)])
def test_terminology_window_has_zero_vertical_layout_shift_across_states_tabs_and_notices(
    layout_app, mode, width, height
) -> None:
    preferences = SimpleNamespace(
        load=lambda: SimpleNamespace(theme_mode=mode, theme_id=DEFAULT_THEME_ID, diagnostics=())
    )
    service = ThemeService(layout_app, create_builtin_registry(), preferences)
    assert service.start().status is not ThemeApplyStatus.FAILED
    result = service.set_preference(ThemePreference(mode, DEFAULT_THEME_ID), persist=False)
    assert result.snapshot.effective_scheme is (ThemeScheme.LIGHT if mode is ThemeMode.LIGHT else ThemeScheme.DARK)

    window, _ = _window()
    window._preflight_started = True
    try:
        window.resize(width, height)
        window.show()
        settle_layout(layout_app)
        baseline = _landmark_tops(window)

        for assets in (
            _assets(),
            _assets(draft=True, review=12, conflicts=6),
            _assets(draft=True, version=True),
            _assets(version=True),
        ):
            window._workflow.render(assets)
            settle_layout(layout_app)
            assert _landmark_tops(window) == baseline

        for page in (0, 1, 2, 0):
            window.terms_view._set_page(page)
            settle_layout(layout_app)
            assert _landmark_tops(window) == baseline

        window.operation_notice.show_message("短提示")
        settle_layout(layout_app)
        assert _landmark_tops(window) == baseline
        assert not window.operation_notice.details_button.isEnabled()

        window.operation_notice.show_message(
            "这是一条非常长的操作反馈文本，会在窄窗口下触发单行省略而不应换行撑高布局。" * 4
        )
        settle_layout(layout_app)
        assert _landmark_tops(window) == baseline
        assert window.operation_notice.details_button.isEnabled()

        window.operation_notice.clear()
        settle_layout(layout_app)
        assert _landmark_tops(window) == baseline
        assert window.operation_notice.message.text() == ""
    finally:
        _close_window(window)
        service.close()


def test_extract_dialog_hosts_build_settings_and_auto_triggers_preflight(monkeypatch) -> None:
    window, _ = _window(preflight_result=object())
    preflights = []
    monkeypatch.setattr(window, "run_preflight", lambda **kwargs: preflights.append(kwargs))
    try:
        window.show()
        _APP.processEvents()
        assert window.terms_view.extract_dialog.isHidden()
        assert isinstance(window.build_view.extraction_options.mode, ElidedComboBox)
        assert isinstance(window.schemes_view.scheme_combo, ElidedComboBox)
        assert isinstance(window.draft_view.filters.scope, ElidedComboBox)
        assert isinstance(window.conflicts_view.risk, ElidedComboBox)

        window.terms_view.extract_button.click()
        _APP.processEvents()
        assert window.terms_view.extract_dialog.isVisible()
        assert window.build_view.isVisible()
        assert preflights == [{"repair": False, "refresh_assets": False}]

        window._preflight_ready(
            TerminologyPreflightViewState(
                ready=True,
                title="来源已就绪",
                message="包含 2 个来源。",
                project_display_name="测试项目",
                variant_display_name="默认版本",
                source_count=2,
            ),
            refresh_assets=False,
        )
        window.build_view.build_requested.emit()
        _APP.processEvents()
        assert window.terms_view.extract_dialog.isHidden()
    finally:
        _close_window(window)


def test_build_progress_renders_in_main_workspace_and_restores_on_completion() -> None:
    window, _ = _window()
    window._preflight_started = True
    try:
        window.show()
        window.terms_view.show_draft()
        assert window.terms_view.pages.currentIndex() == 1

        window._on_task_change(
            TerminologyTaskViewState(
                "run-1",
                TerminologyWorkloadType.BUILD,
                JobState.RUNNING,
                "extract",
                3,
                10,
                "",
                "正在抽取",
                1,
                1,
            )
        )
        assert window.terms_view.pages.currentWidget() is window.terms_view.progress_card
        assert window.terms_view.progress_card.progress.value() == 3

        window._on_task_change(
            TerminologyTaskViewState(
                "run-1",
                TerminologyWorkloadType.BUILD,
                JobState.CANCELLED,
                "finalize",
                3,
                10,
                "",
                "已停止",
                1,
                1,
            )
        )
        assert window.terms_view.pages.currentIndex() == 1
    finally:
        _close_window(window)


def test_task_dialog_pins_close_button_in_footer_outside_scroll_area() -> None:
    window, _ = _window()
    window._preflight_started = True
    try:
        window.workspace.set_current_area(TerminologyArea.REPORTS)
        dialog = window.workspace._dialogs[2]
        assert isinstance(dialog, TerminologyTaskDialog)
        scrolls = dialog.findChildren(QScrollArea)
        assert len(scrolls) >= 1
        scroll = scrolls[0]
        assert not scroll.isAncestorOf(dialog.close_button)
        footer = dialog.close_button.parentWidget()
        assert isinstance(footer, QFrame)
        assert footer.objectName() == "tbDialogFooterBar"
        dialog.close()
    finally:
        _close_window(window)


def test_single_primary_action_in_main_window_across_states() -> None:
    window, _ = _window()
    window._preflight_started = True
    try:
        window.show()
        for assets, expected_primary in (
            (_assets(), window.terms_view.extract_button),
            (_assets(draft=True, conflicts=2, review=3), window.terms_view.attention_button),
            (_assets(draft=True, review=3), window.terms_view.review_button),
            (_assets(draft=True), window.terms_view.workflow.publish_button),
        ):
            window._workflow.render(assets)
            _APP.processEvents()
            primaries = [
                btn
                for btn in (
                    window.schemes_view.import_button,
                    window.terms_view.extract_button,
                    window.terms_view.attention_button,
                    window.terms_view.review_button,
                    window.terms_view.workflow.publish_button,
                )
                if btn.isVisibleTo(window) and btn.property("tbTerminologyPrimary")
            ]
            assert primaries == [expected_primary]
    finally:
        _close_window(window)
