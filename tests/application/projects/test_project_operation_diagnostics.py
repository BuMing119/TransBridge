"""Local project commands must keep storage exceptions out of caller-visible diagnostics."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from tests.application.projects.test_lifecycle import _active, _context, _harness, _project, _refs
from transbridge.application.contracts import DomainError, ErrorCategory, OperationOutcome
from transbridge.application.projects.management import ProjectManagementCommands
from transbridge.application.projects.snapshots import ProjectSnapshotCommands
from transbridge.persistence.v2.baselines import BaselineRegistry


@pytest.fixture
def active():
    return _active(*_refs("project", "variant"))


def _check_failure(result, code, category, advice):
    assert result.outcome is OperationOutcome.FAILED
    assert result.run_id == _context().run_id
    (diagnostic,) = result.diagnostics
    assert (diagnostic.code, diagnostic.category) == (code, category)
    assert advice in diagnostic.message


@pytest.mark.parametrize(
    ("operation", "code", "category", "advice"),
    [
        ("rename", "PROJECT_RENAME_FAILED", ErrorCategory.INPUT, "核对工程名称"),
        ("delete", "PROJECT_DELETE_FAILED", ErrorCategory.CONFLICT, "本地工程列表"),
        ("restore", "SNAPSHOT_RESTORE_FAILED", ErrorCategory.PREREQUISITE, "核对当前翻译版本"),
        ("remove_snapshot", "SNAPSHOT_DELETE_FAILED", ErrorCategory.PREREQUISITE, "历史还原点列表"),
    ],
)
def test_storage_failures_keep_exception_in_logs_only(active, caplog, operation, code, category, advice):
    lifecycle = Mock(active=active)
    storage = Mock()
    error = ValueError("private database diagnostic")
    lifecycle.commit_project_update.side_effect = storage.delete.side_effect = storage.load.side_effect = error
    projects = ProjectManagementCommands(lifecycle, storage, BaselineRegistry())
    snapshots = ProjectSnapshotCommands(lifecycle, storage)
    context = _context()

    if operation == "rename":
        result = projects.rename("新名称", context)
    elif operation == "delete":
        result = projects.delete("project", context, expected_name="project")
    elif operation == "restore":
        result = snapshots.restore("snapshot", context)
    else:
        result = snapshots.delete("snapshot", context)

    _check_failure(result, code, category, advice)
    assert not result.diagnostics[0].details
    assert str(error) not in str(result.to_dict())
    assert any(record.exc_info and record.exc_info[1] is error for record in caplog.records)


def test_snapshot_save_keeps_storage_error_out_of_result(active, caplog):
    harness = _harness(active, {})
    harness.store.fail_stage = "snapshot"

    result = harness.service.save_snapshot("备份", _context())

    _check_failure(result, "SNAPSHOT_SAVE_FAILED", ErrorCategory.INTERNAL, "写入权限和可用空间")
    assert "injected snapshot staging failure" in caplog.text
    assert "injected snapshot staging failure" not in str(result.to_dict())


def test_rename_explains_name_limits_and_preserves_known_domain_errors(active):
    lifecycle = Mock(active=active)
    lifecycle.commit_project_update.side_effect = DomainError(
        ErrorCategory.CONFLICT, "PROJECT_NAME_ALREADY_EXISTS", "已有同名工程。"
    )
    commands = ProjectManagementCommands(lifecycle, Mock(), BaselineRegistry())

    invalid = commands.rename("名" * 81, _context())
    _check_failure(invalid, "PROJECT_RENAME_FAILED", ErrorCategory.INPUT, "1 至 80")
    assert dict(invalid.diagnostics[0].details) == {"reason": "INVALID_NAME"}
    lifecycle.commit_project_update.assert_not_called()
    duplicate = commands.rename("同名", _context())
    _check_failure(duplicate, "PROJECT_NAME_ALREADY_EXISTS", ErrorCategory.CONFLICT, "同名工程")


def test_snapshot_preconditions_keep_specific_recovery_advice(active):
    lifecycle = Mock(active=active)
    storage = Mock()
    commands = ProjectSnapshotCommands(lifecycle, storage)
    wrong_version = commands.delete("snapshot", replace(_context(), variant_id="other"))
    _check_failure(wrong_version, "SNAPSHOT_DELETE_FAILED", ErrorCategory.PREREQUISITE, "切换到目标版本")
    assert dict(wrong_version.diagnostics[0].details) == {"reason": "VARIANT_CHANGED"}
    storage.delete.assert_not_called()

    lifecycle.active = replace(active, project=_project(active.project_ref, (active.formal_variant_ref,), revision=1))
    dirty = commands.restore("snapshot", _context())
    _check_failure(dirty, "SNAPSHOT_RESTORE_FAILED", ErrorCategory.PREREQUISITE, "先保存工程中的来源变更")
    assert dict(dirty.diagnostics[0].details) == {"reason": "SAVE_SOURCES"}
    storage.load.assert_not_called()

    lifecycle.active = active
    storage.load.return_value = Mock(revision=1, source_fingerprints=("other",))
    mismatch = commands.restore("snapshot", _context())
    _check_failure(mismatch, "SNAPSHOT_RESTORE_FAILED", ErrorCategory.PREREQUISITE, "恢复匹配的源文件")
    assert dict(mismatch.diagnostics[0].details) == {"reason": "MATCH_SOURCES"}
    lifecycle.commit_active_variant.assert_not_called()
