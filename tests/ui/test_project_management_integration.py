"""The history list operates on real project snapshots through its coordinator."""

from datetime import datetime
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox

from tests.ui.test_v2_project_transfer import host_for
from transbridge.application.projects import ProjectProvisioningRequest
from transbridge.ui import context as context_module
from transbridge.ui.coordinators.project_transfer_coordinator import ProjectTransferCoordinator
from transbridge.ui.project_management_dialogs import SnapshotHistoryDialog


def test_snapshot_picker_keeps_same_name_revision_and_id_prefix_distinguishable(monkeypatch):
    records = [SimpleNamespace(name="同名", revision=3, identity="12345678" + tail) for tail in ("A", "B")]
    host = SimpleNamespace(context=SimpleNamespace(active_project_id="project", active_variant_id="variant"))
    transfer = ProjectTransferCoordinator(host)
    monkeypatch.setattr(transfer, "list_snapshots", lambda _scope, *, on_result: on_result(records))
    monkeypatch.setattr(QInputDialog, "getItem", lambda _owner, _title, _label, items, *_args: (items[1], True))
    chosen = []
    transfer._choose_snapshot(lambda item, _scope: chosen.append(item.identity), "选择还原点")
    assert chosen == ["12345678B"]


def test_history_list_creates_restores_and_deletes_real_snapshots(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        context_module.ParatranzConfig, "create_or_load", lambda: SimpleNamespace(token="", user_id=None)
    )
    host, services = host_for(tmp_path / "history")

    def start(operation, *, on_result=None, on_error=None, on_finished=None, before_start=None, **_kwargs):
        if before_start is not None:
            before_start()
        result = operation()
        if on_result is not None:
            on_result(result)
        if on_finished is not None:
            on_finished()
        return True

    def confirm_snapshot(box):
        assert box.windowTitle() in ("确认恢复", "确认删除历史还原点")
        assert original.identity in box.informativeText()
        assert box.button(QMessageBox.StandardButton.Yes).property("tbSemanticState") == "error"
        assert box.escapeButton() is box.button(QMessageBox.StandardButton.No)
        if box.windowTitle() == "确认删除历史还原点":
            assert box.defaultButton() is box.button(QMessageBox.StandardButton.No)
        return QMessageBox.StandardButton.Yes

    host.start_foreground_task = start
    clock = SimpleNamespace(now=lambda: datetime(2026, 3, 5, 13, 15, 17))
    monkeypatch.setattr("transbridge.ui.coordinators.project_transfer_coordinator.datetime", clock)
    original_name = "恢复前-2026-03-05 13:15:17"
    monkeypatch.setattr(QInputDialog, "getText", lambda *_args: (original_name, True))
    monkeypatch.setattr(QMessageBox, "exec", confirm_snapshot)
    dialog = None
    try:
        commands = services.gui_project_commands
        request = host.runtime_context
        assert commands.create_project(ProjectProvisioningRequest("历史列表验证"), request).is_success
        assert commands.replace_labels({}, {"original": {"name": "原始标签"}}, request).is_success
        app.processEvents()
        transfer = ProjectTransferCoordinator(host)
        dialog = SnapshotHistoryDialog(host, host.context, transfer=transfer)
        dialog.show()
        assert dialog._snapshots.count() == 0
        assert not dialog._restore.isEnabled()

        dialog._create.click()
        app.processEvents()
        assert dialog._snapshots.count() == 1
        original = dialog._snapshots.item(0).data(Qt.ItemDataRole.UserRole)
        assert original.name == original_name
        assert commands.replace_labels({}, {"changed": {"name": "修改后的标签"}}, request).is_success
        app.processEvents()

        dialog._snapshots.setCurrentRow(0)
        dialog._restore.click()
        app.processEvents()
        restored = services.project_lifecycle.active.variant.snapshot().to_dto().envelope.data
        assert restored["label_library"] == {"original": {"name": "原始标签"}}
        snapshots = services.project_snapshots.list(request)
        assert len(snapshots) == dialog._snapshots.count() == 2
        backup = next(item for item in snapshots if item.identity != original.identity)
        assert backup.name == f"{original_name}（2）"
        assert original in snapshots and backup.identity != original.identity
        assert dialog._snapshots.currentItem().data(Qt.ItemDataRole.UserRole) == original

        dialog._delete.click()
        app.processEvents()
        assert [item.identity for item in services.project_snapshots.list(request)] == [backup.identity]
        assert dialog._snapshots.count() == 1
        assert dialog._snapshots.currentRow() == -1 and not dialog._delete.isEnabled()
        assert services.project_lifecycle.active.variant.snapshot().to_dto().envelope.data == restored
    finally:
        if dialog is not None:
            dialog.close()
        host.close()
        host.context.close_projection()
        services.close()
