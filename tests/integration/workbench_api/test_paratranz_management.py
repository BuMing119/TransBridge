"""Verify the export confirmation survives script exit, but cannot follow a new binding."""

import os

import pytest

from tests.integration.workbench_api.test_codex_workflow import desktop as desktop_fixture
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb
from transbridge.application.ports.paratranz import ExternalServiceCategory, ExternalServiceError
from transbridge.application.tasks import CancellationToken
from transbridge.paratranz.paratranz_client import ParatranzClient

desktop = desktop_fixture
pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop entry point")]


def test_sdk_binding_change_rejects_stale_preview_and_replay(desktop, monkeypatch):
    app, window, transport = desktop
    window.context.config.user_id = 7
    writes = []

    def request(_client, method, path, **_kwargs):
        if (method, path) == ("GET", "/projects"):
            return [{"id": 42, "name": "One"}, {"id": 43, "name": "Two"}]
        assert path == "/projects/43/artifacts"
        if method == "POST":
            writes.append(path)
            return {"id": 8, "status": 1}
        assert method == "GET"
        return [{"id": len(writes) + 1}]

    monkeypatch.setattr(ParatranzClient, "_request", request)

    def task(action, **params):
        with transport.connect(transport.launch_id) as client:
            handle = client.ops.tasks.start(f"paratranz.{action}", params, operation_id=tb.new_operation_id())
            return handle.wait()

    def script():
        assert task("binding").result.selected_project is None
        task("bind", project_id=42)
        first = task("preview_export", mode="trigger")
        assert first.result.project_id == 42
        task("bind", project_id=43)
        with pytest.raises(tb.WorkbenchError, match="BINDING_CHANGED"):
            task("export", preview_task_id=first.id, confirmed=True)
        second = task("preview_export", mode="trigger")
        assert not writes
        assert task("export", preview_task_id=second.id, confirmed=True).result.status == "ready"
        with pytest.raises(tb.WorkbenchError, match="TASK_CONSUMED"):
            task("export", preview_task_id=second.id, confirmed=True)

    run_script(app, script)
    assert writes == ["/projects/43/artifacts"]
    assert window.context.paratranz_binding["project_id"] == 43
    assert window.tool_windows.assistant_panel is None


def test_accepted_export_recovers_after_polling_failure_without_another_post(desktop, monkeypatch):
    app, window, transport = desktop
    window.context.config.user_id = 7
    calls = []
    offline = True

    def request(_client, method, path, **_kwargs):
        calls.append((method, path))
        if path == "/projects/42/artifacts":
            return {"id": 19, "status": 0} if method == "POST" else []
        if (method, path) == ("GET", "/projects/42/jobs/19"):
            if offline:
                raise ExternalServiceError(ExternalServiceCategory.TIMEOUT, "synthetic-private-value")
            return {"id": 19, "status": 1}
        pytest.fail(f"unexpected request {method} {path}")

    monkeypatch.setattr(ParatranzClient, "_request", request)
    monkeypatch.setattr(CancellationToken, "wait", lambda *_: False)

    def task(action, **params):
        with transport.connect(transport.launch_id) as client:
            handle = client.ops.tasks.start(f"paratranz.{action}", params, operation_id=tb.new_operation_id())
            return handle.wait()

    preview = run_script(app, lambda: task("preview_export", mode="trigger", project_id=42))
    receipt = run_script(app, lambda: task("export", preview_task_id=preview.id, confirmed=True))
    assert receipt.result.status == "pending" and receipt.result.job.id == 19
    assert receipt.result.poll_error == "REMOTE_TIMEOUT"
    assert "synthetic-private-value" not in repr(receipt)
    offline = False
    found = run_script(app, lambda: task("export_status", export_task_id=receipt.id))
    assert found.result.status == "succeeded" and found.result.project_id == 42
    assert calls.count(("POST", "/projects/42/artifacts")) == 1
    before = len(calls)
    with pytest.raises(tb.WorkbenchError, match="INVALID_ARGUMENT"):
        run_script(app, lambda: task("export_status", export_task_id=receipt.id, project_id=43))
    window.context.config.user_id = 8
    with pytest.raises(tb.WorkbenchError, match="ACCOUNT_CHANGED"):
        run_script(app, lambda: task("export_status", export_task_id=receipt.id))
    assert len(calls) == before
