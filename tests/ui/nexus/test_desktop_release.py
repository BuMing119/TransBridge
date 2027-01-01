"""Exercise the actual desktop, runtime, network adapters and journal without network access."""

from dataclasses import replace
from functools import partial
from unittest.mock import Mock

from PyQt6.QtWidgets import QDialogButtonBox
import pytest

from tests.contracts.config.test_unified_repository import MemoryStore
from tests.integration.nexus.test_publish_protocol import ADD, FINALISE, KEY, SyntheticNexus
from tests.ui.test_file_desk_integration import desk_window as desk_fixture
from tests.ui.test_project_creation_reuse import _until, shared_plugin_window as project_fixture
from transbridge.application.nexus.contracts import NexusError
from transbridge.bootstrap.nexus import build_nexus_client
from transbridge.bootstrap.nexus_services import NexusServices
from transbridge.config.nexus import NexusConfig
from transbridge.config.repository import ConfigRepository
from transbridge.persistence.nexus import ReleaseStore
from transbridge.ui.nexus.package_dialog import PackageDialog
from transbridge.ui.nexus.release_review import ReleaseReview
from transbridge.ui.operations.write_dialog import WritePlanDialog

desk_window = desk_fixture
shared_plugin_window = project_fixture


def test_external_package_is_published_once_and_disconnected_history_is_hidden(desk_window, tmp_path, monkeypatch):
    server = SyntheticNexus(tmp_path, add=True)
    config = NexusConfig(
        ConfigRepository(tmp_path / "nexus.ini", legacy_path=tmp_path / "legacy", credential_store=MemoryStore()),
        client_factory=partial(build_nexus_client, transport=server),
    )
    config.apply(config.preferences, generation=0, verified=config.verify(KEY, generation=0))
    window = desk_window
    window.app_runtime.use_cases.register("nexus_config", config)
    monkeypatch.setattr("transbridge.nexus.uploads._storage_request", server.storage)
    monkeypatch.setattr(NexusServices, "journal", staticmethod(lambda: ReleaseStore(server.db)))
    window.show_nexus("mods")
    mods = window.nexus_widget.currentWidget().widget()
    assert not server.reads and not server.writes and window.context.active_project_id is None
    mods._refresh.click()
    _until(lambda: mods._mods.count() == 1)
    mods._mods.setCurrentRow(0)
    mods._open.click()
    _until(mods._release.isEnabled)
    mods._release.click()
    window.nexus_coordinator.open_archive(server.archive)
    editor = window.nexus_widget.currentWidget().widget()
    editor._fields.name.setText("Chinese")
    editor._fields.version.setText("1.1")
    editor._fields.category.setCurrentIndex(1)
    editor._fields.description.setText("中文补丁")
    _until(editor._review.isEnabled)
    editor._review.click()
    _until(lambda: editor.findChild(ReleaseReview) is not None)
    assert not server.writes and not server.db.exists()
    dialog = editor.findChild(ReleaseReview)
    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
    window.show_nexus("mods")
    _until(lambda: "文件已发布" in editor._status.text())
    assert server.writes == ["/uploads", "PUT", FINALISE, ADD]
    assert window.nexus_widget.current_page == "mods"
    (record,) = ReleaseStore(server.db).list_records(41)
    assert record.version_id == "802" and record.intent.plan().scope.project_id is None
    window.show_nexus("release")
    read_all = Mock(wraps=ReleaseStore(server.db).list_records)
    monkeypatch.setattr(ReleaseStore, "list_records", read_all)
    editor._review.click()
    _until(lambda: window.nexus_widget.current_page == "history")
    history = window.nexus_widget.currentWidget().widget()
    _until(lambda: history._records.count() == 1)
    assert "1.1" in history._file.text()
    read_all.assert_not_called()
    config.apply(config.preferences, generation=config.generation, disconnect=True)
    assert history._records.count() == 0 and not mods._release.isEnabled()
    assert ReleaseStore(server.db).list_records(41) == (record,)
    assert server.writes.count(ADD) == 1


def test_real_project_export_and_package_stamp_the_saved_translation_revision(shared_plugin_window, tmp_path):
    window = shared_plugin_window.window
    context = window.context
    request = window.runtime_context
    window.show_workbench()
    window.operation_plan_facade.begin_write(
        context, output_format="plugin.sse", target_path=str(tmp_path / "Export.esp")
    )
    _until(lambda: window.findChild(WritePlanDialog) is not None)
    export = window.findChild(WritePlanDialog)
    _until(export._confirm_button.isEnabled)
    export._confirm_button.click()
    _until(lambda: export._checks.property("tbStatusId") == "completed")
    action = next(b for b in export._write_actions if b.text() == "打包汉化…")
    action.click()
    dialog = window.findChild(PackageDialog)
    _until(dialog.isVisible)
    dialog.path.setText(str(tmp_path / "汉化.zip"))
    _until(dialog.build.isEnabled)
    dialog.build.click()
    _until(dialog.release.isVisible)
    dialog.release.click()
    _until(lambda: window.nexus_widget.current_page == "release")
    editor = window.nexus_widget.currentWidget().widget()
    _until(lambda: editor._origin is not None)
    scope = editor._origin
    assert scope.project_id == context.active_project_id
    assert scope.source_ids == (context.active_slot.source_id,)
    assert scope.variant_revision == context.variant_revision
    services = NexusServices(window.app_runtime.use_cases)
    assert services.matches_export(scope)
    assert not services.matches_export(replace(scope, source_evidence=()))
    entry = next(iter(context.collection))
    assert context.update_projected_entry(entry.identity, translation="您好", stage=1).is_success
    assert context.project_commands.save(request).is_success
    with pytest.raises(NexusError, match="变化"):
        services.matches_export(scope)
