from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication
import pytest

from tests.ui.tools.ai_read_projection_support import wait_for
from transbridge.application.translation import build_polish_report_snapshot
from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.config.repository import ConfigRepository
from transbridge.config.ui_preferences import ThemeMode, UiPreferenceRepository
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.paratranz.config_manager import LLMConfig
from transbridge.ui.foundation.adapters import ThemeView
from transbridge.ui.foundation.builtins import DEFAULT_THEME_ID, create_builtin_registry
from transbridge.ui.foundation.theme_service import ThemePreference, ThemeService
from transbridge.ui.tools.ai_translator import config_presenter as config_module
from transbridge.ui.tools.ai_translator.ai_translator_window import AITranslatorWindow
from transbridge.ui.tools.ai_translator.task_result_dialog import TaskResultDialog


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _theme(qapp: QApplication, tmp_path: Path) -> tuple[ThemeService, ThemeView]:
    path = tmp_path / "ui.ini"
    preferences = UiPreferenceRepository(
        ConfigRepository(path, legacy_path=path, credential_store=UnavailableCredentialStore())
    )
    service = ThemeService(qapp, create_builtin_registry(), preferences)
    service.start()
    service.set_preference(ThemePreference(ThemeMode.LIGHT, DEFAULT_THEME_ID), persist=False)
    return service, ThemeView(service)


def test_theme_revision_preserves_run_scope_inputs_report_and_subscription_lifecycle(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch,
) -> None:
    config = LLMConfig(api_key="test-key", model="test-model")
    monkeypatch.setattr(config_module.LLMConfig, "load_from_file", lambda: config)
    context = SimpleNamespace(
        slots={},
        collection=None,
        esp_path=None,
        current_project=None,
        label_library={},
        entry_labels={},
    )
    workbench = SimpleNamespace(filtered_entries=lambda: (), locate_entry=lambda _entry_id: None)
    service, theme_view = _theme(qapp, tmp_path)
    baseline_subscriptions = theme_view.active_subscription_count
    from tests.ui.tools.ai_runtime_support import ai_task_runtime

    window = AITranslatorWindow(context, workbench, theme_view=theme_view, task_runtime=ai_task_runtime())
    report_entry = TranslationEntry(
        id="report-entry",
        key="REPORT",
        original="Source",
        translation="旧译文",
        stage=1,
        context="INFO:FULL",
    )
    report_result = SimpleNamespace(
        original_translation="旧译文",
        polished_translation="新译文",
        confidence=0.8,
        changes=(),
        note="",
        needs_arbitration=False,
    )
    report_snapshot = build_polish_report_snapshot(
        {report_entry.id: report_result},
        [report_entry],
        accepted_entry_ids=(report_entry.id,),
        run_id="theme-report-run",
    )
    record = {
        "run_id": report_snapshot.run_id,
        "sources": [{"key": "polish", "label": "润色来源", "snapshot": report_snapshot.to_dict()}],
    }
    report = TaskResultDialog(record, theme_view=theme_view)
    wait_for(lambda: not report._projecting)
    report.table.selectRow(0)
    window._view.controls.model_edit.setText("unsaved-model-draft")
    scope_before = window._scope_presenter.state
    request = window._run_controller.begin(
        "translate",
        config,
        [SimpleNamespace(id="entry-1", key="key-1")],
        esp_path=None,
    )
    run_spec = request.spec
    subscriptions = theme_view.active_subscription_count

    changed = service.set_preference(ThemePreference(ThemeMode.DARK, DEFAULT_THEME_ID), persist=False)
    qapp.processEvents()

    assert changed.snapshot is not None
    assert window._theme_binding.revision == changed.snapshot.revision
    assert report._theme.revision == changed.snapshot.revision
    assert window._view.controls.model_edit.text() == "unsaved-model-draft"
    assert window._scope_presenter.state == scope_before
    assert window._run_controller.active_request is request
    assert request.run_id == run_spec.run_id
    assert request.spec is run_spec
    assert report.record is record
    assert report.sources.currentData() == "polish"
    assert "新译文" in report.detail.toPlainText()
    assert window._view.controls.preflight_label.accessibleName() == "AI 运行条件"
    assert theme_view.active_subscription_count == subscriptions

    window.close()
    report.close()
    report.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert theme_view.active_subscription_count == baseline_subscriptions
    theme_view.close()
    service.close()
