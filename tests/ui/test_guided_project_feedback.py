"""Guided creation keeps editable inputs and shows only user-facing diagnostics."""

import pytest

from tests.ui.test_start_center_guided_project import _Commands
from transbridge.application.contracts import (
    Diagnostic,
    DiagnosticSeverity,
    DomainError,
    ErrorCategory,
    OperationResult,
)
from transbridge.ui.coordinators.guided_project_coordinator import GuidedDraftPhase, GuidedProjectCoordinator


@pytest.mark.parametrize("field", ["project", "variant"])
def test_invalid_draft_explains_name_limit_before_submitting(field, caplog):
    commands = _Commands()
    coordinator = GuidedProjectCoordinator(commands, object())
    coordinator.begin(None)
    rename = coordinator.set_project_name if field == "project" else coordinator.set_variant_name
    rename("名" * 81)

    assert not coordinator.create()
    assert not commands.prepared and not commands.committed
    assert coordinator.state.diagnostic_code == "PROJECT_DRAFT_INVALID"
    message = coordinator.state.diagnostic_message
    assert "工程名称" in message and "翻译版本名称" in message and "80" in message
    assert "printable characters" not in message and "printable characters" in caplog.text
    rename("名" * 80)
    assert coordinator.create() and coordinator.state.phase is GuidedDraftPhase.COMPLETED


@pytest.mark.parametrize("stage", ["prepare", "commit"])
def test_unknown_diagnostic_keeps_code_and_logs_details_without_showing_them(stage, caplog):
    commands = _Commands()
    failure = OperationResult.failed(DomainError(ErrorCategory.INPUT, "UNKNOWN_SCHEMA", "private schema detail"))
    if stage == "prepare":
        commands.prepare_create = lambda *_: failure
    else:
        commands.commit_create = lambda *_args, **_kwargs: failure
    coordinator = GuidedProjectCoordinator(commands, object())
    coordinator.begin("D:/mods/Test.esp")

    assert coordinator.create()
    assert coordinator.state.phase is GuidedDraftPhase.FAILED
    assert coordinator.state.preview_token is None
    assert coordinator.state.diagnostic_code == "UNKNOWN_SCHEMA"
    expected = (
        "无法准备新工程。请检查所选文件和工程名称。"
        if stage == "prepare"
        else "无法完成工程创建。请返回开始页查看本地工程。"
    )
    assert coordinator.state.diagnostic_message == expected
    assert "private schema detail" in caplog.text


def test_commit_warnings_are_localized_and_deduplicated_without_failing_creation(caplog):
    commands = _Commands()
    preference = Diagnostic(
        "PROJECT_ACTIVE_PREFERENCE_WRITE_FAILED", "private pointer detail", DiagnosticSeverity.WARNING
    )
    warning = Diagnostic("UNKNOWN_WARNING", "private warning detail", DiagnosticSeverity.WARNING)
    info = Diagnostic("INFO", "private info", DiagnosticSeverity.INFO)
    commands.commit_create = lambda *_args, **_kwargs: OperationResult.completed(
        {"project_id": "project"}, diagnostics=(preference, warning, info, warning)
    )
    created = []
    coordinator = GuidedProjectCoordinator(commands, object(), on_created=created.append)
    coordinator.begin(None)

    assert coordinator.create()
    assert created == [{"project_id": "project"}]
    assert coordinator.state.phase is GuidedDraftPhase.COMPLETED
    assert coordinator.state.completion_notes == (
        "工程数据已保存，但下次启动时可能需要手动打开工程。",
        "请核对新工程的内容和设置。",
    )
    assert "private pointer detail" in caplog.text and "private warning detail" in caplog.text


@pytest.mark.parametrize(
    ("code", "category", "hint"),
    [
        ("INITIAL_TRANSLATION_CONFLICT", ErrorCategory.CONFLICT, "译文或状态不一致"),
        ("INITIAL_STRINGS_PLUGIN_REQUIRED", ErrorCategory.INPUT, "Strings 目录只能用于插件"),
        ("INITIAL_STRINGS_DIRECTORY_REQUIRED", ErrorCategory.INPUT, "选择一个 Strings 目录"),
        ("INITIAL_TRANSLATION_CONFLICT", ErrorCategory.INTERNAL, "无法准备新工程"),
    ],
)
def test_translation_errors_explain_donor_choice_without_blaming_primary_source(code, category, hint):
    commands = _Commands()
    commands.prepare_create = lambda *_: OperationResult.failed(
        DomainError(category, code, "private donor detail", details={"source_location": "D:/mods/Test.xml"})
    )
    coordinator = GuidedProjectCoordinator(commands, object())
    coordinator.begin("D:/mods/Test.xml")
    coordinator.set_translation_options(
        enabled=True, path="D:/donors", format_hint="strings-directory", replace_existing=False, strings_lang="chinese"
    )
    assert coordinator.create()
    assert coordinator.state.diagnostic_code == code
    message = coordinator.state.diagnostic_message
    assert hint in message and "无法导入" not in message and "private donor detail" not in message
    if category is ErrorCategory.INTERNAL:
        assert "Test.xml" not in message and "冲突" not in message
    else:
        assert "Test.xml" in message and "译文来源" in message


@pytest.mark.parametrize(
    ("paths", "location", "expected"),
    [
        (("Base.esp",), None, "Base.esp"),
        (("Base.esp", "Patch.esp"), "D:/mods/Patch.esp", "Patch.esp"),
        (("Base.esp", "Patch.esp"), None, "部分来源"),
    ],
)
def test_no_updates_note_uses_source_names_without_reading_diagnostic_text(paths, location, expected):
    commands = _Commands()
    details = {"source_location": location} if location else {}
    warning = {"code": "INITIAL_TRANSLATION_NO_UPDATES", "details": details, "message": "private preview detail"}
    commands.prepare_create = lambda *_: OperationResult.completed({
        "token": "preview",
        "request_fingerprint": "fingerprint",
        "diagnostics": [warning, warning],
    })
    coordinator = GuidedProjectCoordinator(commands, object())
    coordinator.begin_sources(paths)
    assert coordinator.create()
    (note,) = coordinator.state.completion_notes
    assert expected in note and "未产生更新" in note and "保留" in note and "替换" in note
    assert "private" not in note and "D:/mods" not in note
