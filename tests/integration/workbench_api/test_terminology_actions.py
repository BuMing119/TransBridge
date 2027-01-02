"""Exercise production terminology preflight on an unbound, synthetic desktop project."""

from dataclasses import replace
import os
from types import SimpleNamespace

import pytest

from tests.integration.workbench_api.test_codex_workflow import _action, _scripts, desktop as desktop_fixture
from tests.integration.workbench_api.test_workbench_scripts import run_script
from transbridge import sdk as tb
from transbridge.application.tasks import JobSpec, JobState, OwnerRef
from transbridge.application.terminology_sync.service import TerminologySyncApplicationService
from transbridge.paratranz.terms_service import ParaTranzTermsService

desktop = desktop_fixture
pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop entry point")]


def test_translation_actions_opt_in_to_the_current_launchs_native_sync_jobs(desktop):
    app, window, transport = desktop
    script = _scripts(app, transport)
    tasks = window.app_runtime.tasks
    scope = window.context.active_version_identity
    owner = OwnerRef("workbench", "workbench", *scope, session_id=transport.launch_id)
    other = OwnerRef("workbench", "workbench", *scope, session_id="unrelated")
    spec = JobSpec("operation.terminology_sync.reconcile", "line", "plan", metadata=(("token", "do-not-export"),))
    mine, theirs = tasks.submit(spec, owner).ref, tasks.submit(spec, other).ref
    try:
        assert not script(_action, "translation.status").tasks
        assert not script(_action, "translation.control", action="stop", all_tasks=True).affected_task_ids
        report = script(_action, "translation.status", include_terminology=True)
        assert report.active_count == 1
        (item,) = report.tasks
        assert item.job_id == item.task_id == mine.job_id and item.run_id == mine.run_id
        assert item.status == "queued" and not item.is_terminal
        assert item.capabilities.cancel and not item.capabilities.pause
        assert "do-not-export" not in repr(item) and transport.launch_id not in repr(item)
        target = {"task_id": mine.job_id, "include_terminology": True}
        failed = script(_action, "translation.control", action="pause", **target)
        assert list(failed.failed_task_ids) == [mine.job_id]
        stopped = script(_action, "translation.control", action="stop", **target)
        assert list(stopped.affected_task_ids) == [mine.job_id]
        assert script(_action, "translation.status", **target).is_terminal
        assert tasks.get(mine, owner).state is JobState.CANCELLED
        assert tasks.get(theirs, other).state is JobState.QUEUED
    finally:
        for ref, actor in ((mine, owner), (theirs, other)):
            if not tasks.get(ref, actor).is_terminal:
                tasks.cancel(ref, actor)


def test_unbound_project_exposes_preflight_and_inbound_history_without_remote_access(desktop, monkeypatch):
    app, window, transport = desktop
    monkeypatch.setattr(ParaTranzTermsService, "from_config", lambda _config: SimpleNamespace(close=lambda: None))
    queue = window.context.mod_tasks
    gui = replace(
        queue.request,
        permissions=frozenset({"gui", "tasks:manage", "entry.translation.write"}),
        metadata=(("entrypoint", "gui"),),
    )
    monkeypatch.setattr(queue, "request", gui)
    original = TerminologySyncApplicationService.preflight
    requests = []

    def capture(service, context, mode):
        requests.append(context)
        return original(service, context, mode)

    monkeypatch.setattr(TerminologySyncApplicationService, "preflight", capture)

    def task(action, **params):
        with transport.connect(transport.launch_id) as client:
            handle = client.ops.tasks.start(action, params, operation_id=tb.new_operation_id())
            return handle.wait(timeout=10).result

    def inspect():
        preflight = task("terms.preflight", mode="bidirectional")
        assert not preflight.available and not preflight.can_activate
        assert preflight.mapping_status == "no_target"
        with pytest.raises(tb.WorkbenchError):
            task("terms.plan", mode="bidirectional")
        assert task("terms.inbound").total == 0
        return preflight.project_id, preflight.variant_id

    assert run_script(app, inspect) == window.context.active_version_identity
    assert queue.request == gui
    assert requests
    for request in requests:
        assert request.owner_id == dict(request.metadata)["entrypoint"] == "workbench"
        assert request.session_id == transport.launch_id
        assert request.permissions == {"entry.translation.write"}


def test_disconnect_revokes_only_terminology_jobs_owned_by_this_launch(desktop, monkeypatch):
    app, window, transport = desktop
    tasks = window.app_runtime.tasks
    scope = window.context.active_version_identity
    owner = OwnerRef("workbench", "workbench", *scope, session_id=transport.launch_id)
    other = OwnerRef("workbench", "workbench", *scope, session_id="unrelated")
    spec = JobSpec("operation.terminology_sync.reconcile", "line", "plan")
    queued = []

    def enqueue(_service, _ref, actor, *, cancelled):
        assert actor == owner and not cancelled()
        queued.append(tasks.submit(spec, actor).ref)
        return queued[0]

    monkeypatch.setattr(ParaTranzTermsService, "from_config", lambda _config: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(TerminologySyncApplicationService, "reconcile", enqueue)

    def reconcile():
        with transport.connect(transport.launch_id) as client:
            handle = client.ops.tasks.start(
                "terms.reconcile", {"job_id": "test", "run_id": "test"}, operation_id=tb.new_operation_id()
            )
            return handle.wait(timeout=10).result.job_id

    assert run_script(app, reconcile) == queued[0].job_id
    mine = queued[0]
    theirs = tasks.submit(spec, other).ref
    another_job = tasks.submit(JobSpec("operation.unrelated", "input", "plan"), owner).ref
    try:
        window.workbench_bridge.disconnect()
        assert tasks.get(mine, owner).state is JobState.CANCELLED
        assert tasks.get(theirs, other).state is JobState.QUEUED
        assert tasks.get(another_job, owner).state is JobState.QUEUED
    finally:
        for ref, actor in ((mine, owner), (theirs, other), (another_job, owner)):
            if not tasks.get(ref, actor).is_terminal:
                tasks.cancel(ref, actor)
