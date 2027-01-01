"""Only reviewed user guidance crosses the desktop project diagnostic boundary."""

from types import SimpleNamespace

from PyQt6.QtWidgets import QMessageBox
import pytest

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, ErrorCategory
from transbridge.ui.coordinators.project_management_coordinator import ProjectManagementCoordinator
from transbridge.ui.coordinators.variant_coordinator import VariantCoordinator
from transbridge.ui.project_feedback import project_diagnostic, project_failure
from transbridge.ui.version_persistence import VersionPersistence


@pytest.mark.parametrize("missing", ["project_commands", "runtime_context"])
def test_missing_save_ports_explain_what_to_keep(missing):
    identity = ("project", "version")
    context = SimpleNamespace(active_version_identity=identity, project_commands=object(), runtime_context=object())
    setattr(context, missing, None)
    persistence = VersionPersistence(context, identity)
    with pytest.raises(RuntimeError, match="当前翻译版本.*保留未保存的译文"):
        persistence.freeze_save_project()


@pytest.mark.parametrize("category", [None, *ErrorCategory])
def test_unknown_diagnostic_uses_the_callers_action_for_any_category(category):
    item = Diagnostic("NEW_CODE", "sqlite3.OperationalError: C:/temp/private.sqlite3", category=category)
    assert project_diagnostic(item, "请重新选择工程。") == "请重新选择工程。"


@pytest.mark.parametrize("category", [ErrorCategory.INTERNAL, "internal"])
def test_internal_category_wins_over_recognised_code(category):
    item = Diagnostic("PERMISSION_DENIED", "raw exception", category=category)
    assert project_diagnostic(item, "请核对工程。") == "请核对工程。"


def test_repeated_diagnostics_keep_distinct_actions_and_log_the_cause(caplog):
    hidden = Diagnostic("FUTURE_CODE", "storage detail", category=ErrorCategory.CONFLICT)
    denied = Diagnostic("PERMISSION_DENIED", "private path")
    result = SimpleNamespace(diagnostics=(hidden, denied, hidden, denied))
    message = project_failure(result, "请重新选择工程。")
    assert message.splitlines() == ["请重新选择工程。", "没有访问工程文件的权限，请检查文件夹权限。"]
    assert "storage detail" in caplog.text and "FUTURE_CODE" in caplog.text


@pytest.mark.parametrize(
    ("code", "reason", "detail", "action"),
    [
        ("PROJECT_RENAME_FAILED", "INVALID_NAME", "Project catalog name is invalid", "80"),
        ("PROJECT_RENAME_FAILED", None, "database busy", "核对工程名称"),
        ("PROJECT_NAME_ALREADY_EXISTS", None, "database conflict", "同名"),
        ("PROJECT_DELETE_FAILED", None, "project changed before deletion", "工程列表"),
    ],
)
def test_management_dialog_gives_the_user_a_next_step(monkeypatch, code, reason, detail, action):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _host, _title, text: warnings.append(text))
    details = (("reason", reason),) if reason else ()
    result = SimpleNamespace(is_success=False, diagnostics=(Diagnostic(code, detail, details=details),))
    coordinator = ProjectManagementCoordinator(object())
    if code == "PROJECT_DELETE_FAILED":
        coordinator._finish_delete(result, "原名")
    else:
        coordinator._finish_rename(result, "原名", "a" * 81)
    assert len(warnings) == 1
    assert action in warnings[0] and detail not in warnings[0] and code not in warnings[0]


@pytest.mark.parametrize(
    ("code", "reason", "advice"),
    [
        ("SNAPSHOT_RESTORE_FAILED", "INCOMPLETE_REGISTRY", "来源登记不完整"),
        ("SNAPSHOT_RESTORE_FAILED", "SAVE_SOURCES", "先保存"),
        ("SNAPSHOT_DELETE_FAILED", "VARIANT_CHANGED", "切换到目标版本"),
        ("SNAPSHOT_RESTORE_FAILED", "private reason", "核对当前翻译版本"),
        ("SNAPSHOT_DELETE_FAILED", ["invalid"], "重新打开历史还原点列表"),
    ],
)
def test_snapshot_advice_is_selected_by_reason_without_echoing_details(code, reason, advice):
    item = Diagnostic(code, "private text", details=(("reason", reason),))
    message = project_diagnostic(item, "操作未完成。")
    assert advice in message and "private" not in message and "invalid" not in message


def test_success_does_not_echo_technical_warning_or_hide_other_actions():
    messages = []
    warning = DiagnosticSeverity.WARNING
    result = SimpleNamespace(
        is_success=True,
        diagnostics=(
            Diagnostic("NEW_WARNING", "raw trace", warning),
            Diagnostic("PROJECTION_EVENT_FAILED", "projection error", warning),
        ),
    )
    coordinator = VariantCoordinator(SimpleNamespace(show_message=messages.append))
    coordinator._finish_v2_variant_operation(result, success_message="版本已创建", reload_source=False)
    assert len(messages) == 1 and messages[0].startswith("版本已创建")
    assert "重新打开" in messages[0] and "raw trace" not in messages[0] and "projection error" not in messages[0]
