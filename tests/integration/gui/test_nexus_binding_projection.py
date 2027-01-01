# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from tests.integration.gui.test_app_context_projection import _application, _Config
from transbridge.application.contracts import RequestContext
from transbridge.application.projects import ProjectProvisioningRequest
from transbridge.application.projects.nexus_binding import NexusProjectBinding, NexusTarget
from transbridge.bootstrap import build_runtime
from transbridge.ui import context as context_module
from transbridge.ui.app import create_workbench_context


def test_workbench_projects_publish_only_current_project_mapping(monkeypatch, tmp_path):
    _application()
    monkeypatch.setattr(context_module.ParatranzConfig, "create_or_load", lambda: _Config())
    runtime = build_runtime(settings={"persistence_v2_root": tmp_path})
    request = RequestContext("nexus-application-test")
    context = create_workbench_context(runtime, request)
    try:
        commands = context.project_commands
        bindings = context.nexus_commands
        assert bindings.capture() is None
        assert context.nexus_binding is None
        changes, cloud = [], []
        context.nexus_binding_changed.connect(changes.append)
        context.paratranz_binding_changed.connect(cloud.append)
        targets = []
        previous = None
        for page_id in (10, 20):
            result = commands.create_project(ProjectProvisioningRequest(f"工程 {page_id}"), request)
            assert result.is_success, result.diagnostics
            assert context.nexus_binding is None
            target = NexusTarget(page_id, str(page_id), "file", 7)
            binding = NexusProjectBinding(targets=(target,))
            scope = bindings.capture()
            assert scope.project_id == context.active_project_id
            if previous is not None:
                assert not bindings.save(binding, previous, account_id=7, verified_targets=(target,)).is_success
            saved = bindings.save(binding, scope, account_id=7, verified_targets=(target,))
            assert saved.is_success, saved.diagnostics
            assert context.nexus_binding == binding
            assert context.project_revision == saved.value["project_revision"]
            previous = scope
            targets.append(binding)
        assert changes == [targets[0], None, targets[1]]
        assert cloud == []
    finally:
        context.close_projection()
        runtime.close()
