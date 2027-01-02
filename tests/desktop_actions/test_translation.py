"""Use two real plugin sources and a controllable local model substitute."""

from contextlib import closing
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

from jsonschema import Draft202012Validator
import pytest

from tests.application.projects.test_categorized_upload import _snapshot, project as plugin_fixture
from transbridge.ai_translator.translation_entry_outcomes import TranslationEntryOutcome
from transbridge.ai_translator.translator import TranslationResult
from transbridge.application.contracts import RequestContext
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.preflight.inputs import ORIGINAL_KNOWN
from transbridge.application.sync.download_task_results import DownloadTaskResults
from transbridge.application.translation.result_merge import ResultConflictPolicy, ResultEntryChange, ResultEntryState
from transbridge.config.llm import LLMConfig
from transbridge.config.task_results import TaskResultPreferences
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.desktop_actions import reports, translation
from transbridge.desktop_actions.execution.task_manager import TaskManager
from transbridge.desktop_actions.execution.task_runtime_bridge import task_metadata
from transbridge.desktop_actions.execution.types import ExecutionContext
from transbridge.persistence.task_store import TaskStore

project = plugin_fixture


def test_direct_request_and_desktop_dispatch_keep_the_same_workbench_owner():
    request = RequestContext("workbench", project_id="p", variant_id="v", session_id="window")
    scope = task_metadata(request, {"entrypoint": "gui", "session_id": "other"})
    assert (
        scope
        == task_metadata(ExecutionContext(request_context=request), {})
        == {
            "owner_id": "workbench",
            "entrypoint": "workbench",
            "project_id": "p",
            "variant_id": "v",
            "session_id": "window",
        }
    )


class _Run:
    def __init__(self, project, store):
        services, _service, request, *_ = project
        self.lifecycle = services.project_lifecycle
        active = self.lifecycle.active
        self.project_id = active.project_ref.identity.value
        self.variant_id = active.formal_variant_ref.identity.value
        self.request = replace(
            request,
            owner_id="workbench",
            session_id="window-one",
            project_id=self.project_id,
            variant_id=self.variant_id,
        )
        self.entered, self.release, self.returned = Event(), Event(), Event()
        self.calls = []
        self.keys = None
        self.editing = set()
        self.generation = 0
        slots = {
            source.source_id: SimpleNamespace(
                source_id=source.source_id,
                source_namespace=source.entries[0].identity.namespace.value,
                collection=TranslationEntryCollection(source.entries),
                source_snapshot=object(),
            )
            for source in _snapshot(project).sources
        }
        self.app = SimpleNamespace(
            slots=slots,
            task_store=store,
            active_version_identity=(self.project_id, self.variant_id),
            project_commands=services.gui_project_commands,
            runtime_context=request,
            translation_task_executor=self._translate,
            task_result_preferences_provider=lambda: TaskResultPreferences(
                ai_policy=ResultConflictPolicy.PREFER_INCOMING
            ),
        )
        self.switch(0)

    def switch(self, index):
        self.generation += 1
        self.app.active_key = tuple(self.app.slots)[index]
        self.app.active_slot = self.app.slots[self.app.active_key]
        self.app.collection = self.app.active_slot.collection

    def execution(self, *, detached=False):
        generation = self.generation

        def verify(keys):
            if self.generation != generation:
                raise TaskError("SOURCE_CHANGED", "当前来源已改变")
            if self.editing.intersection(keys):
                raise TaskError("EDIT_BUSY", "正在编辑")

        ctx = ExecutionContext(app_context=self.app, request_context=self.request)
        ctx.require_editable = verify
        return ctx

    def ui(self, callback):
        return callback(self.app)

    def require_editable(self, keys):
        self.execution().require_editable(keys)

    def check(self):
        if self.generation != self.call_generation:
            raise TaskError("SOURCE_CHANGED", "当前来源已改变")

    def _translate(self, *, source, owner, progress_callback, **options):
        self.calls.append((source, owner, options))
        progress_callback(source.key, "translate", 0, len(source.entries), "Starting")
        self.entered.set()
        assert self.release.wait(10)
        translated = TranslationResult(
            entry_outcomes={
                entry.identity: TranslationEntryOutcome(entry.identity, "succeeded", "模型译文", 1)
                for entry in source.translate_entries
            }
        )
        self.returned.set()
        return [SimpleNamespace(task=source, translation=translated, polish={}, error="")]

    def texts(self):
        return {entry.entry_key: entry.translation for entry in self.lifecycle.active.variant.snapshot().entries}

    def call(self, operation, **params):
        self.call_generation = self.generation
        name = f"translation.{operation}"
        actions = reports if name in reports.ACTIONS else translation
        Draft202012Validator(actions.ACTIONS[name].schema()).validate(params)
        return actions.execute(self, name, params).data

    def start(self):
        self.keys = (next(iter(self.app.collection)).identity,)
        started = self.call("start", agent="codex", scope="selection")
        assert self.entered.wait(5)
        return started["task_id"], started["result_id"]

    def finish(self, task_id):
        self.release.set()
        execution = TaskManager().get_handle(task_id)
        assert execution.join(execution.ref.run_id, timeout=5)
        return self.call("status", task_id=task_id)


@pytest.fixture
def desktop(project, monkeypatch, tmp_path):
    TaskManager.reset()
    config = LLMConfig(retrieval_enabled=False)
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda: config)
    run = _Run(project, TaskStore(tmp_path / "task-storage"))
    yield run
    run.release.set()
    TaskManager.reset()


def test_pause_reconnect_and_resume_own_job_preserves_concurrent_manual_edit(desktop):
    task_id, result_id = desktop.start()
    running = desktop.call("status")
    assert running["active_count"] == 1
    assert running["tasks"][0]["progress"]["total"] == 1
    assert desktop.request.session_id not in repr(running)
    assert desktop.call("control", action="pause", task_id=task_id)["status"] == "paused"
    desktop.release.set()
    assert desktop.returned.wait(5)
    assert desktop.call("status", task_id=task_id)["status"] == "paused"
    (key,) = desktop.keys
    assert desktop.app.project_commands.update_entry(key, desktop.request, translation="人工稿", stage=3).is_success
    assert desktop.call("control", action="resume", task_id=task_id)["status"] == "running"
    done = desktop.finish(task_id)
    assert done["status"] == "completed" and done["result"]["merge"]["kept_current_count"] == 1
    assert desktop.texts()[key] == "人工稿"
    store = desktop.app.task_store.recovery(owner_id="workbench", session_id=desktop.request.session_id)
    record = store.load(result_id)
    assert record["origin"] == record["entrypoint"] == record["owner_id"] == "workbench"
    assert record["session_id"] == desktop.request.session_id
    assert record["execution_config"]["provider"] == "codex"
    assert not record["execution_config"]["model"]
    assert record["conflict_policy"] == "keep_current"
    assert desktop.calls[0][1] == desktop.request and desktop.calls[0][2]["config"].provider == "codex"
    assert desktop.call("merge_history", result_id=result_id, kind="conflicts")["total"] > 0
    desktop.call("merge", result_id=result_id)
    assert desktop.texts()[key] == "人工稿" and len(desktop.calls) == 1
    reviewed = desktop.lifecycle.active.variant.revision
    choice = dict(result_id=result_id, confirmed=True, policy="prefer_incoming", expected_variant_revision=reviewed)
    desktop.editing.add(key)
    with pytest.raises(TaskError, match="正在编辑"):
        desktop.call("merge", **choice)
    desktop.editing.clear()
    desktop.switch(1)
    with pytest.raises(TaskError, match="原来源"):
        desktop.call("merge", **choice)
    desktop.switch(0)
    assert desktop.call("merge", **choice)["merge"]["applied_count"] == 1
    assert desktop.texts()[key] == "模型译文" and len(desktop.calls) == 1


@pytest.mark.parametrize("reason", ["source", "editing", "stop"])
def test_late_result_stays_detached_until_original_source_can_receive_saved_candidates(desktop, reason):
    task_id, result_id = desktop.start()
    (target,) = desktop.keys
    if reason == "source":
        desktop.switch(1)
    elif reason == "editing":
        desktop.editing.add(target)
    else:
        desktop.call("control", action="stop", task_id=task_id)
    done = desktop.finish(task_id)
    assert set(desktop.texts().values()) == {""}
    if reason == "stop":
        assert done["status"] == "cancelled"
    else:
        assert done["result"]["error"]
        with pytest.raises(TaskError):
            desktop.call("merge", result_id=result_id)
    desktop.switch(0)
    desktop.editing.clear()
    assert desktop.call("merge", result_id=result_id)["merge"]["applied_count"] == 1
    assert desktop.texts()[target] == "模型译文"
    assert list(desktop.texts().values()).count("模型译文") == 1
    desktop.call("merge", result_id=result_id)
    assert len(desktop.calls) == 1


def test_other_launch_and_variant_cannot_control_load_or_apply(desktop):
    task_id, result_id = desktop.start()
    original = desktop.request
    for field in ("session_id", "variant_id", "project_id", "owner_id"):
        desktop.request = replace(original, **{field: "different"})
        with pytest.raises(TaskError):
            desktop.call("status", task_id=task_id)
        with pytest.raises(TaskError):
            desktop.call("control", action="stop", task_id=task_id)
    translation.revoke("window-two")
    desktop.request = original
    assert desktop.call("status", task_id=task_id)["status"] == "running"
    desktop.call("control", action="pause", task_id=task_id)
    translation.revoke(original.session_id)
    assert desktop.finish(task_id)["status"] == "cancelled"
    for field in ("session_id", "variant_id", "project_id", "owner_id"):
        desktop.request = replace(original, **{field: "different"})
        with pytest.raises(TaskError):
            desktop.call("results", result_id=result_id)
        with pytest.raises(TaskError):
            desktop.call("merge", result_id=result_id)
    assert set(desktop.texts().values()) == {""}


def test_missing_original_is_rejected_before_task_or_model_start(desktop):
    first = next(iter(desktop.app.collection))
    missing = replace(first, metadata=(*first.metadata, (ORIGINAL_KNOWN, False)))
    desktop.app.collection = desktop.app.active_slot.collection = TranslationEntryCollection([missing])
    desktop.keys = (missing.identity,)
    with pytest.raises(TaskError) as rejected:
        desktop.call("start", agent="codex", scope="selection")
    assert rejected.value.code == "SOURCE_INPUT_REQUIRED"
    assert not desktop.calls
    assert not TaskManager().list_active()


def test_empty_selection_never_expands_to_all_rows(desktop):
    desktop.keys = ()
    with pytest.raises(TaskError):
        desktop.call("start", agent="codex", scope="selection")
    assert not desktop.calls


def test_cancel_before_worker_admission_does_not_leave_phantom_preparing_record(desktop, monkeypatch):
    manager = TaskManager()
    start_thread = manager.start_thread

    def cancel_first(identifier, target):
        assert manager.cancel(identifier)
        return start_thread(identifier, target)

    monkeypatch.setattr(manager, "start_thread", cancel_first)
    started = desktop.call("start", agent="codex", scope="source")
    assert desktop.finish(started["task_id"])["status"] == "cancelled"
    assert not desktop.calls
    assert desktop.call("history")["rows"] == []


def test_terminal_observer_gets_saved_receipt_without_waiting_for_worker_to_exit(desktop):
    task_id, _ = desktop.start()
    observed = []
    manager = TaskManager()

    def observe(event):
        if event.snapshot.ref.job_id != task_id:
            return
        state = manager.get_status(task_id)
        if state["is_terminal"]:
            observed.append(state["result"])

    with closing(manager.runtime.subscribe(observe)):
        desktop.finish(task_id)
    assert observed and observed[0]["merge"]["applied_count"] == 1


def test_merge_waits_for_the_original_worker_to_publish_before_reading_candidates(desktop, monkeypatch):
    task_id, result_id = desktop.start()
    desktop.editing.update(desktop.keys)

    def publish(_interval):
        # The real job holds the on-disk lease until it publishes its result.
        assert desktop.finish(task_id)["result"]["error"]
        desktop.editing.clear()

    monkeypatch.setattr(translation, "sleep", publish)
    assert desktop.call("merge", result_id=result_id)["merge"]["applied_count"] == 1
    assert desktop.texts()[desktop.keys[0]] == "模型译文" and len(desktop.calls) == 1


def test_merge_wait_does_not_stop_a_running_job_or_follow_another_source(desktop, monkeypatch):
    task_id, result_id = desktop.start()
    clock = iter((0, 2))
    with monkeypatch.context() as patch:
        patch.setattr(translation, "monotonic", lambda: next(clock))
        with pytest.raises(TaskError) as error:
            desktop.call("merge", result_id=result_id)
        assert error.value.code == "TASK_RESULT_BUSY"
    monkeypatch.setattr(translation, "sleep", lambda _interval: desktop.switch(1))
    with pytest.raises(TaskError) as error:
        desktop.call("merge", result_id=result_id)
    assert error.value.code == "SOURCE_CHANGED"
    assert desktop.call("status", task_id=task_id)["status"] == "running"
    assert desktop.finish(task_id)["result"]["error"]
    assert set(desktop.texts().values()) == {""}


def test_status_only_projects_business_counts_and_redacted_diagnostics(desktop):
    task_id, _ = desktop.start()
    desktop.finish(task_id)
    receipt = TaskManager().get_handle(task_id).result
    receipt.update(error=f"session {desktop.request.session_id} secret=TEST_SECRET", logs=["private log"])
    receipt["merge"]["debug"] = "private merge log"
    projected = desktop.call("status", task_id=task_id)
    assert projected["result"]["merge"]["applied_count"] == 1
    for text in (desktop.request.session_id, "TEST_SECRET", "private"):
        assert text not in repr(projected)


def test_return_to_same_file_requires_new_merge_after_source_epoch_changed(desktop):
    task_id, result_id = desktop.start()
    desktop.switch(1)
    desktop.switch(0)
    status = desktop.finish(task_id)
    assert status["result"]["error"] and set(desktop.texts().values()) == {""}
    assert desktop.call("merge", result_id=result_id)["merge"]["applied_count"] == 1
    assert len(desktop.calls) == 1


def test_download_requires_explicit_current_source_subset_and_retains_other_candidates(desktop):
    saved = DownloadTaskResults(desktop.app.task_store, desktop.request, desktop.app.project_commands, "download")
    changes = []
    for slot in desktop.app.slots.values():
        entry = next(iter(slot.collection))
        base = ResultEntryState(entry.identity, entry.original, entry.translation, entry.stage, entry.context)
        changes.append(ResultEntryChange(base, replace(base, translation="下载译文", stage=1)))
    saved.retain(changes, (), state="pending_confirmation")
    saved.close()
    with pytest.raises(TaskError, match="明确确认"):
        desktop.call("merge", result_id="download", scope="source")
    with pytest.raises(TaskError, match="scope"):
        desktop.call("merge", result_id="download", confirmed=True)
    assert set(desktop.texts().values()) == {""}
    for index, change in enumerate(changes):
        desktop.switch(index)
        merged = desktop.call("merge", result_id="download", scope="source", confirmed=True)
        assert merged["other_source_count"] == 1 and merged["merge"]["applied_count"] == 1
        assert desktop.texts()[change.base.entry_key] == "下载译文"
        assert list(desktop.texts().values()).count("下载译文") == index + 1
    assert not desktop.calls


def test_missing_download_source_is_not_reported_as_a_choice_between_sources(desktop):
    saved = DownloadTaskResults(desktop.app.task_store, desktop.request, desktop.app.project_commands, "download")
    entry = next(iter(desktop.app.collection))
    base = ResultEntryState(entry.identity, entry.original, entry.translation, entry.stage, entry.context)
    saved.retain((ResultEntryChange(base, replace(base, translation="下载译文", stage=1)),), (), state="completed")
    saved.close()
    desktop.switch(1)
    with pytest.raises(TaskError, match="没有属于当前来源") as error:
        desktop.call("merge", result_id="download", scope="source")
    assert error.value.code == "SOURCE_CHANGED"
    assert set(desktop.texts().values()) == {""}
