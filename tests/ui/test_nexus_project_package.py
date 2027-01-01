from zipfile import ZipFile

from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox
import pytest

from tests.ui.test_v2_project_transfer import host_for
from transbridge.application.projects import ProjectProvisioningRequest
from transbridge.application.projects.nexus_binding import NexusBindingCommands, NexusProjectBinding, NexusTarget
from transbridge.persistence.project_store.format import PROJECT_FILENAME
from transbridge.ui.coordinators.project_transfer_coordinator import ProjectTransferCoordinator


@pytest.mark.parametrize("selection", ["normal", "compatible", "cancel"])
def test_project_package_compatibility_is_an_explicit_save_option(tmp_path, monkeypatch, selection):
    app = QApplication.instance() or QApplication([])
    host, services = host_for(tmp_path / "workspace")
    try:
        context = host.runtime_context
        assert host.project_commands.create_project(ProjectProvisioningRequest("汉化"), context).is_success
        commands = NexusBindingCommands(services.project_lifecycle, context)
        binding = NexusProjectBinding(targets=(NexusTarget(page_id=2, mod_id="43", file_id="456", account_id=7),))
        saved = commands.save(binding, commands.capture(), account_id=7, verified_targets=binding.targets)
        assert saved.is_success, saved.diagnostics
        app.processEvents()
        destination = tmp_path / "结果.transbridge"

        def choose(parent, _title, _name, filters):
            assert parent is host
            normal, compatible, _all = filters.split(";;")
            assert "不含 Nexus 关联" in compatible
            if selection == "cancel":
                return "", ""
            return str(destination), compatible if selection == "compatible" else normal

        monkeypatch.setattr(QFileDialog, "getSaveFileName", choose)
        monkeypatch.setattr(QMessageBox, "information", lambda *_args: None)
        ProjectTransferCoordinator(host).export_transbridge()
        if selection == "cancel":
            assert not destination.exists()
        else:
            with ZipFile(destination) as package:
                assert (b'"nexus"' in package.read(PROJECT_FILENAME)) == (selection == "normal")
        original = services.projects.read_snapshot(services.project_lifecycle.active.project_ref)
        assert original.envelope.data["remote_bindings"]["nexus"] == binding.to_dict()
    finally:
        host.close()
        services.close()
