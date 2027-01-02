# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Hand actual offline build results to the same release actions used by the desktop."""

from dataclasses import replace
import json
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile

import pytest

from tests.application.mod_tasks.test_fomod_review import _installer
from tests.application.mod_tasks.test_release import _Run
from tests.plugin_fixtures import write_plugin
from transbridge.application.mod_tasks import catalog
from transbridge.application.mod_tasks.queue import Job, Scope, TaskQueue
from transbridge.application.mod_tasks.types import TaskError

_TARGET = {"page_id": 123, "name": "Patch", "version": "2.0"}


def _call(run, action, **params):
    catalog.validate(action, params)
    run.id = uuid4().hex
    result = catalog.execute(run, action, params)
    run.results[run.id] = (action, result)
    return run.id, json.loads(json.dumps(result.data))


def _build(run, target, key):
    root = target.parent
    if key == "package_task_id":
        source = write_plugin(root / "Patch.esp", [(0x812, "Guard", "守卫")])
        preview_id, _ = _call(run, "nexus.preview_package", paths=[str(source)])
        task_id, _ = _call(run, "nexus.package", preview_task_id=preview_id, output_path=str(target))
        return task_id
    run.use_cases = SimpleNamespace(names=lambda: ())
    run.ctx.dictionary_base_dir = root / "tm"
    task_id, data = _call(
        run,
        "fomod.translate",
        new_archive=_installer(root / "new.zip", "Armor", "Iron armor"),
        old_archive=_installer(root / "translated.zip", "护甲", "铁甲"),
        old_original_archive=_installer(root / "original.zip", "Armor", "Iron armor"),
        output_archive=str(target),
        scope="xml",
        ai_enabled=False,
    )
    assert data["status"] == "published"
    return task_id


@pytest.mark.parametrize("key", ["package_task_id", "fomod_task_id"])
def test_preview_checks_original_receipt_and_keeps_review_through_publication(tmp_path, key):
    run = _Run(tmp_path)
    target = tmp_path / "output.zip"
    task_id = _build(run, target, key)
    params = {**_TARGET, key: task_id}
    original = target.read_bytes()
    with ZipFile(target, "w") as archive:
        archive.writestr("Replacement.esp", b"other")
    with pytest.raises(TaskError, match="改变|不符"):
        _call(run, "nexus.preview_release", **params)
    target.write_bytes(original)
    preview_id, preview = _call(run, "nexus.preview_release", **params)
    assert preview["ready"] and not run.remote.writes
    if key == "fomod_task_id":
        assert preview["archive"]["fomod"]["xml"]["translated"] == 2
        assert "铁甲" not in json.dumps(preview, ensure_ascii=False)
    else:
        assert preview["archive"]["members"] == ["Patch.esp"]
        assert "fomod" not in preview["archive"]
    _, receipt = _call(run, "nexus.publish", preview_task_id=preview_id, confirmed=True)
    assert receipt["published"] and run.remote.uploaded == original
    _, history = _call(run, "nexus.releases", release_id=receipt["release_id"])
    assert history["records"][0]["archive"] == receipt["archive"]
    plan = run.nexus.journal().get(receipt["release_id"]).intent.plan()
    assert plan.scope.project_id is None and (plan.archive.fomod is not None) == (key == "fomod_task_id")


def test_preview_and_publish_inputs_cannot_redirect_the_chosen_archive_or_target(tmp_path):
    run = _Run(tmp_path)
    for fields in ({}, {"archive_path": str(run.archive), "package_task_id": "unexpected"}):
        with pytest.raises(TaskError, match="请选择一个"):
            _call(run, "nexus.preview_release", **_TARGET, **fields)
    preview_id = run.preview()
    with pytest.raises(TaskError):
        _call(run, "nexus.publish", preview_task_id=preview_id, confirmed=True, page_id=456)
    assert not run.remote.writes


def test_oversized_preview_never_becomes_a_publishable_result(tmp_path):
    run = _Run(tmp_path)
    scope = Scope(("workbench", "test"), ("project", "variant"), 1, run.generation)
    job = Job(scope, "preview", "nexus.preview_release")
    # Even a tiny request may require a diff beyond the queue's 768 KiB budget.
    run.remote.page = replace(run.remote.page, description="旧正文" * 90_000)
    params = {**_TARGET, "archive_path": str(run.archive), "page_description": "短说明"}
    queue = TaskQueue()
    try:
        status = queue.start(job, params, lambda _: run, run.check)
        deadline = monotonic() + 10
        while status["status"] == "running" and monotonic() < deadline:
            sleep(0.01)
            status = queue.status(scope, job.id)
        assert status["status"] == "failed" and status["error"]["code"] == "LIMIT_EXCEEDED"
        with pytest.raises(TaskError):
            queue.previous(scope, job.id, (job.action,), consume=True)
        assert not run.remote.writes
    finally:
        queue.close()
