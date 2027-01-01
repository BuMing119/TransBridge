"""Use the desktop's production submitter, file publisher and real output paths."""

from collections import Counter
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox, QPushButton
import pytest

from tests.ui.operations.test_production_facade import _runtime
from tests.ui.operations.test_strict_write_routes import _context, _texts
from tests.ui.operations.test_target_plugin_workflow import qapp as qapp_fixture
from tests.ui.operations.test_write_schemes import _schemes
from transbridge.application.contracts import RequestContext
from transbridge.application.io.operation_write import HydratedWritePreflightService
from transbridge.application.io.publish import OsPublishFilesystem
from transbridge.application.tasks import OwnerRef
from transbridge.ui.operations.production import build_operation_plan_facade
from transbridge.ui.operations.write_schemes import PREFIX

qapp = qapp_fixture


def _wait_until(predicate):
    deadline = monotonic() + 45
    while not predicate() and monotonic() < deadline:
        QTest.qWait(15)
    assert predicate()


@pytest.fixture
def desktop(qapp, tmp_path):
    runtime = _runtime()
    facade = build_operation_plan_facade(runtime, RequestContext("gui"))
    owner = OwnerRef("gui", "gui.operation-plan")
    yield SimpleNamespace(facade=facade, tasks=runtime.tasks, owner=owner, output=tmp_path / "output")
    _wait_until(lambda: not facade._coordinator._preflight_workers)
    for window in tuple(facade._coordinator._owned_windows.values()):
        window.close()
    qapp.processEvents()


def _intercept(monkeypatch, fails):
    calls = Counter()
    publish = OsPublishFilesystem.atomic_replace

    def replace(fs, source, destination):
        target = Path(destination)
        calls[target] += 1
        if target in fails and calls[target] == 1:
            raise PermissionError("locked")
        return publish(fs, source, destination)

    monkeypatch.setattr(OsPublishFilesystem, "atomic_replace", replace)
    return calls


def _start(desktop, context, **options):
    window = desktop.facade.begin_write(context, batch=True, output_directory=str(desktop.output), **options)
    assert window._confirm_button.text() == "导出"
    window._confirm_button.click()
    window._confirm_button.click()
    _wait_until(lambda: not (window._preflight_running or window._execution_running or window._automatic_export))
    assert window._checks.property("tbStatusId") == "partial", (window._checks.text(), window._details.toPlainText())
    return window


def _button(window, label):
    return next(button for button in window.findChildren(QPushButton) if button.text() == label and button.isVisible())


@pytest.mark.slow
def test_real_85_success_15_failed_one_click_retries_exactly_fifteen(desktop, tmp_path, monkeypatch):
    context = _context(tmp_path, 100)
    targets = [desktop.output / Path(source).name for source in context.slots]
    failures = set(targets[::7])
    checks = Counter()
    preflight = HydratedWritePreflightService.preflight

    def check(service, draft, **options):
        checks[Path(draft.target_path)] += 1
        return preflight(service, draft, **options)

    monkeypatch.setattr(HydratedWritePreflightService, "preflight", check)
    calls = _intercept(monkeypatch, failures)
    window = _start(desktop, context)
    assert checks == calls == Counter(targets)
    assert {path for path in targets if not path.exists()} == failures
    assert "已完成 85 个文件" in window._checks.text()
    assert "未能导出 15 个" in window._checks.text()
    previous = desktop.tasks.list(desktop.owner)[0].ref
    assert window._confirm_button.isHidden()
    assert desktop.facade.can_retry_write(previous, desktop.owner)
    retry = _button(window, "重试失败的文件")
    assert _button(window, "打开输出位置").isEnabled()
    retry.click()
    retry.click()
    assert desktop.facade.retry_write(previous, desktop.owner) is None
    child = desktop.facade._retry_windows[previous.run_id]
    _wait_until(lambda: child._checks.property("tbStatusId") == "completed")
    assert checks == calls == Counter(targets) + Counter(failures)
    assert all(_texts(path) == ["译文0", "译文1"] for path in failures)
    assert len(desktop.tasks.list(desktop.owner)) == 2
    child.close()
    assert not desktop.facade.can_retry_write(previous, desktop.owner)
    assert not retry.isEnabled()


@pytest.mark.parametrize("format_id", ("auto", "json.paratranz"))
def test_retry_reconfirms_only_failed_files_and_detects_a_second_external_edit(
    desktop, tmp_path, monkeypatch, format_id
):
    target = desktop.output / ("source-1.esp" if format_id == "auto" else "source-1.json")
    calls = _intercept(monkeypatch, {target})
    window = _start(desktop, _context(tmp_path, 2), output_format=format_id)
    previous = desktop.tasks.list(desktop.owner)[0].ref
    window.close()
    target.write_bytes(b"first edit")
    prompts = []

    def overwrite(_parent, _title, message, *_args):
        prompts.append(message)
        if len(prompts) == 1:
            target.write_bytes(b"second edit")
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", overwrite)
    child = desktop.facade.retry_write(previous, desktop.owner)
    _wait_until(lambda: "目标文件已变化" in child._checks.text())
    assert len(prompts) == 1 and target.name in prompts[0]
    assert target.read_bytes() == b"second edit" and calls[target] == 1
    assert not child._overwrite.isChecked()
    child._confirm_button.click()
    _wait_until(lambda: child._checks.property("tbStatusId") == "completed")
    assert calls[target] == 2 and len(prompts) == 2
    assert sum(calls.values()) == 3
    assert [path.read_bytes() for path in desktop.output.glob("*.bak")] == [b"second edit"]


def test_unknown_durability_excluded_from_retry_and_project_revision_invalidates_input(desktop, tmp_path, monkeypatch):
    context = _context(tmp_path, 2)
    context.variant_revision = 7
    target = desktop.output / "source-1.esp"
    calls = _intercept(monkeypatch, {target})

    def fail_sync(_fs, _path):
        raise OSError("uncertain")

    monkeypatch.setattr(OsPublishFilesystem, "fsync_directory", fail_sync)
    window = _start(desktop, context)
    previous = desktop.tasks.list(desktop.owner)[0].ref
    receipt = desktop.facade.read_task_result(previous, desktop.owner)
    assert [item["status"] for item in receipt.value["outcomes"]] == ["unknown", "failed"]
    assert "待核实" in window._checks.text()
    assert desktop.facade.can_retry_write(previous, desktop.owner)
    context.variant_revision += 1
    assert not desktop.facade.can_retry_write(previous, desktop.owner)
    assert desktop.facade.retry_write(previous, desktop.owner) is None
    assert sum(calls.values()) == 2


def test_same_filename_in_two_scheme_directories_keeps_each_projection(desktop, tmp_path, monkeypatch):
    dialogs = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args: dialogs.append(args) or QMessageBox.StandardButton.No)
    source = _schemes()
    first, second = [desktop.output / name / "source-0.esp" for _, name in source.choices]
    calls = _intercept(monkeypatch, {second})
    window = desktop.facade.begin_write(_context(tmp_path), export_schemes=source)
    window._field_edits["scheme_directory"].setText(str(desktop.output))
    for key, _ in source.choices:
        window._field_edits[PREFIX + key].setChecked(True)
    window._confirm_button.click()
    _wait_until(lambda: not (window._preflight_running or window._execution_running or window._automatic_export))
    assert not dialogs
    assert window._checks.property("tbStatusId") == "partial", window._checks.text()
    assert _texts(first)[0] == "甲译名" and not second.exists()
    assert window._confirm_button.isHidden()
    child = desktop.facade.retry_write(desktop.tasks.list(desktop.owner)[0].ref, desktop.owner)
    _wait_until(lambda: not (child._preflight_running or child._execution_running or child._automatic_export))
    assert child._checks.property("tbStatusId") == "completed", child._checks.text()
    assert calls == Counter({first: 1, second: 2})
    assert _texts(second)[0] == "乙译名"


def test_decline_overwrite_does_not_publish_unrelated_new_output(desktop, tmp_path, monkeypatch):
    desktop.output.mkdir()
    target = desktop.output / "source-1.esp"
    target.write_bytes(b"existing")
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.No)
    window = desktop.facade.begin_write(_context(tmp_path, 2), batch=True, output_directory=str(desktop.output))
    window._confirm_button.click()
    _wait_until(lambda: "已取消替换" in window._checks.text())
    assert not desktop.tasks.list(desktop.owner)
    assert tuple(desktop.output.iterdir()) == (target,)
    assert target.read_bytes() == b"existing"


def test_io_error_after_replace_is_not_replayed(desktop, tmp_path, monkeypatch):
    publish = OsPublishFilesystem.atomic_replace
    written = []

    def replace_and_disconnect(fs, source, destination):
        publish(fs, source, destination)
        written.append(Path(destination))
        if len(written) == 1:
            raise OSError("no receipt after replace")

    monkeypatch.setattr(OsPublishFilesystem, "atomic_replace", replace_and_disconnect)
    window = _start(desktop, _context(tmp_path, 2))
    job = desktop.tasks.list(desktop.owner)[0]
    receipt = desktop.facade.read_task_result(job.ref, desktop.owner)
    assert [item["status"] for item in receipt.value["outcomes"]] == ["unknown", "succeeded"]
    assert "待核实" in window._checks.text()
    assert not desktop.facade.can_retry_write(job.ref, desktop.owner)
    assert len(written) == 2 and all(path.exists() for path in written)


def test_same_bytes_after_replace_are_not_evidence_that_no_publication_occurred(desktop, tmp_path, monkeypatch):
    context = _context(tmp_path)
    target = tmp_path / "output.esp"
    first = desktop.facade.begin_write(context, target_path=str(target))
    first._confirm_button.click()
    _wait_until(lambda: first._checks.property("tbStatusId") == "completed")
    original = target.read_bytes()
    first.close()
    publish = OsPublishFilesystem.atomic_replace

    def disconnect(fs, source, destination):
        publish(fs, source, destination)
        raise OSError("no receipt")

    monkeypatch.setattr(OsPublishFilesystem, "atomic_replace", disconnect)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    second = desktop.facade.begin_write(context, target_path=str(target))
    second._confirm_button.click()
    _wait_until(lambda: not (second._preflight_running or second._execution_running or second._automatic_export))
    assert target.read_bytes() == original
    assert "待核实" in second._checks.text()
    assert "备份文件" in second._checks.text()
    assert second._confirm_button.isHidden()
