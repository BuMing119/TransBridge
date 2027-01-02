"""Temporary desktop projects populated through the same file operations as workbench scripts."""

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from PyQt6.QtWidgets import QApplication
import pytest

from transbridge.application.contracts import RequestContext
from transbridge.application.projects import ProjectProvisioningRequest
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.desktop_actions.execution.types import ExecutionContext
from transbridge.desktop_actions.source_import import run_file_operation
from transbridge.persistence.task_store import TaskStore
from transbridge.ui.context import AppContext


@pytest.fixture
def project(tmp_path, monkeypatch):
    with file_project(tmp_path, monkeypatch) as case:
        yield case


@contextmanager
def file_project(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        "transbridge.ui.context.ParatranzConfig.create_or_load",
        lambda: SimpleNamespace(base_url="https://example.invalid", user_id=1),
    )
    services = build_persistence_v2_services(
        tmp_path / "project", id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now"
    )
    request = RequestContext("fixture", run_id=uuid4().hex, authorized_roots=(str(tmp_path),), session_id=uuid4().hex)
    context = AppContext(
        project_projection=services.project_projection,
        project_commands=services.gui_project_commands,
        runtime_context=request,
        task_store=TaskStore(tmp_path / "task-store-v1"),
        project_text_encodings=services.project_text_encodings,
    )
    try:
        assert services.gui_project_commands.create_project(ProjectProvisioningRequest("Repair"), request).is_success
        source = tmp_path / "source.xml"
        source.write_bytes(Path("tests/contracts/io/fixtures/eet-small.xml").read_bytes())
        yield SimpleNamespace(app=app, services=services, ctx=context, request=request, source=source, root=tmp_path)
    finally:
        context.close_projection()
        services.close()
        app.processEvents()


def load_source(project):
    result = run_file_operation("eet", str(project.source), {}, ExecutionContext(app_context=project.ctx))
    assert result.success, result.message
    return next(iter(project.ctx.collection))


def load_plugin(project, source):
    return run_file_operation("esp", str(source), {}, ExecutionContext(app_context=project.ctx))
