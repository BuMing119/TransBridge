# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""SDK journeys through the real main window, task runtime and paged workbench."""

from contextlib import contextmanager
from dataclasses import replace
from functools import partial
import json
import os
from pathlib import Path
import re
import sys
from threading import Event
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit

from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QPushButton
import pytest

from tests.integration.gui.test_project_paged_workbench import _application, _wait_until
from tests.integration.workbench_api.test_workbench_scripts import Loopback, run_script
from transbridge import sdk as tb
from transbridge.ai_translator.structured_schemas import (
    QUALITY_GATE_BATCH_OUTPUT_SCHEMA,
    REFINEMENT_BATCH_OUTPUT_SCHEMA,
    TERM_EXTRACTION_OUTPUT_SCHEMA,
    TRANSLATION_OUTPUT_SCHEMA,
)
from transbridge.application.contracts import RequestContext
from transbridge.application.projects import ProjectProvisioningRequest, ProjectSourceRequest
from transbridge.application.projects.dictionary_apply import dictionary_library, dictionary_mod_id
from transbridge.application.translation.ai_execution_profile import store_profile_settings
from transbridge.bootstrap import build_runtime
from transbridge.config.llm import LLMConfig
from transbridge.config.paratranz import ParatranzConfig
from transbridge.config.paratranz_credentials import UnavailableCredentialStore
from transbridge.infra.codex_app_server import CodexClient
from transbridge.infra.llm_structured_outputs import extract_structured_output_directive
from transbridge.smart_assistant.tools.task_manager import TaskManager
from transbridge.ui.app import create_workbench_context
from transbridge.ui.coordinators import codex_launch, workbench_bridge
from transbridge.ui.coordinators.workbench_bridge import WorkbenchBridge
from transbridge.ui.main_window import MainWindow

pytestmark = [pytest.mark.integration, pytest.mark.skipif(os.name != "nt", reason="Windows desktop entry point")]


def _project(tmp_path, settings, request):
    template = (Path(__file__).parents[2] / "contracts/io/fixtures/eet-small.xml").read_text(encoding="utf-8")
    record = template[template.index("<ESP>") : template.index("</ESP>") + len("</ESP>")]
    sources = []
    for stem, command in (("Tower", "Open the window."), ("Gate", "Open the door.")):
        dialogue = record.replace("00000001", "00000002").replace("Hello, traveler.", command)
        # Distinguish the sources while deliberately reusing both dialogue IDs.
        name_id = "00000003" if stem == "Tower" else "00000004"
        name = record.replace("00000001", name_id).replace("Hello, traveler.", "Archivist")
        name = name.replace("INFO", "NPC_").replace("NAM1", "FULL")
        path = tmp_path / f"{stem}.xml"
        path.write_text(template.replace(record, record + dialogue + name), encoding="utf-8")
        sources.append(ProjectSourceRequest(str(path)))
    setup = build_runtime(settings)
    try:
        commands = setup.use_cases.resolve("gui_project_commands")
        result = commands.create_project(
            ProjectProvisioningRequest("Two files", source=sources[0], additional_sources=(sources[1],)), request
        )
        assert result.is_success, result.diagnostics
    finally:
        setup.close()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr("transbridge.config.paths.default_data_path", lambda: tmp_path / "settings")
    # Keep writable state isolated while using the packaged prompt fallback.
    monkeypatch.setattr(sys, "_MEIPASS", str(Path(__file__).parents[3]), raising=False)
    monkeypatch.chdir(tmp_path)
    app = _application(monkeypatch)
    config = ParatranzConfig(environment={}, credential_store=UnavailableCredentialStore())
    monkeypatch.setattr(ParatranzConfig, "create_or_load", lambda: config)
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda **_: LLMConfig())
    monkeypatch.setattr("transbridge.ui.shell.window_lifecycle.WindowLifecycle.restore_state", lambda _: None)
    monkeypatch.setattr(codex_launch, "documents_directory", lambda: tmp_path / "Documents")
    with _window(tmp_path, monkeypatch, app) as opened:
        yield app, *opened


@contextmanager
def _window(tmp_path, monkeypatch, app, *, shared_store=None):
    tmp_path.mkdir(exist_ok=True)
    monkeypatch.setattr("transbridge.ui.coordinators.project_coordinator.workspace_path", lambda: tmp_path / "ws.json")
    transport = Loopback()
    monkeypatch.setattr(workbench_bridge, "WorkbenchBridge", partial(WorkbenchBridge, transport_factory=transport))
    links = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: links.append(url.toString()) or True)
    settings = {
        "persistence_v2_root": tmp_path / "data",
        "ui_config_path": tmp_path / "config.ini",
        "translation_memory_root": tmp_path / "dictionary",
    }
    request = RequestContext("gui:main-window", run_id="offline", permissions=frozenset({"gui"}))
    _project(tmp_path, settings, request)
    runtime = build_runtime(settings, use_cases={"task_store": shared_store} if shared_store is not None else {})
    if shared_store is None:
        TaskManager.reset()
        TaskManager().bind_runtime(runtime.tasks, projection=runtime.task_projection)
    context = create_workbench_context(runtime, request)
    window = MainWindow(app_context=context, runtime=runtime, runtime_context=request)
    window.show()
    window._window_lifecycle.auto_saver.stop()
    try:
        _wait_until(app, lambda: window.project_open_worker is None and len(context.slots) == 2)
        preview = window.workbench.preview
        _wait_until(app, lambda: preview.workbench_surface.paging.query_ready)
        assert window.tool_windows.assistant_panel is None and not preview.selected_row_entry_keys()
        button = window.findChild(QPushButton, "openInCodex")
        assert button.isVisible() and button.isEnabled()
        button.click()
        _wait_until(app, lambda: bool(links))
        (url,) = links
        assert url.startswith("codex://threads/new?")
        (prompt,) = parse_qs(urlsplit(url).query)["prompt"]
        assert context.project_name in prompt and f"--launch {transport.launch_id}" in prompt
        yield window, transport
    finally:
        window.workbench_bridge.disconnect()
        _wait_until(app, lambda: window.project_open_worker is None and window.save_worker is None)
        window.tool_windows.dispose(wait_for_worker=True)
        window.context.close_projection()
        window.status_presenter.close()
        window._window_lifecycle._close_ready = True
        window.close()
        window.deleteLater()
        if shared_store is None:
            TaskManager.reset()
        runtime.close()
        app.processEvents()


def _offline_provider(monkeypatch, *, before_reply=None):
    config = LLMConfig(workflow_codex_model="offline", retrieval_enabled=False, enable_post_process=False)
    store_profile_settings(config, "translate")
    config.enable_post_process = True
    config.pp_enable_polish = config.pp_enable_arbitration = False
    store_profile_settings(config, "polish")
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda **_: config)
    calls = []

    def run(self, messages, max_tokens, chunk_callback, intent):
        assert self.model == "offline"
        clean, schema = extract_structured_output_directive(messages)
        content = clean[-1]["content"]
        calls.append((schema.name, content))
        if before_reply is not None:
            before_reply(schema)
        if schema == TERM_EXTRACTION_OUTPUT_SCHEMA:
            return '{"results":[]}'
        if schema == TRANSLATION_OUTPUT_SCHEMA:
            entries = json.loads(content.split("<translation_entries>")[1].split("</translation_entries>")[0])
            (key,) = entries
            text = "请关窗。" if "Open the window." in content else "请关门。"
            items = [{"entry_id": key, "translation": text}]
        elif schema == QUALITY_GATE_BATCH_OUTPUT_SCHEMA:
            items = []
            for key, source in re.findall(r"\[ENTRY_ID: (.+)\]\nSource: (.+)", content):
                issue = source.startswith("Open")
                items.append({
                    "entry_id": key,
                    "verdict": "fail" if issue else "pass",
                    "reason": "动作相反" if issue else "准确",
                    "issues": ["动作相反"] if issue else [],
                })
        else:
            assert schema == REFINEMENT_BATCH_OUTPUT_SCHEMA
            (key,) = re.findall("【ENTRY_ID: (.+)】", content)
            items = [
                {
                    "entry_id": key,
                    "refined_translation": "请开窗。" if "Open the window." in content else "请开门。",
                    "fixes_applied": [],
                    "confidence": 0.8,
                    "needs_arbitration": False,
                    "note": "",
                    "review_status": "needs_review",
                    "review_reason": "动作相反，请复核。",
                }
            ]
        response = json.dumps({"results": items}, ensure_ascii=False)
        chunk_callback(response)
        return response

    monkeypatch.setattr(CodexClient, "_run", run)
    return calls


def _action(client, name, **params):
    task = client.ops.tasks.start(name, params, operation_id=tb.new_operation_id()).wait(timeout=10)
    assert task.status == "completed", task
    return task.result


def _finish(client, started, *, timeout=10):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        status = _action(client, "translation.status", task_id=started.task_id)
        if status.is_terminal:
            assert status.result is not None, status
            assert status.status == "completed" and status.result.state == "completed", status
            assert not status.result.error, status
            return
        sleep(0.3 if timeout > 10 else 0.03)
    pytest.fail("Translation did not complete")


def _translate(client):
    assert _action(client, "dictionary.apply").applied == 1
    assert _action(client, "translation.config").model == "offline"
    filters = {"mode": "translate", "stages": [0], "categories": ["对话"]}
    scope = _action(client, "translation.preview", **filters)
    assert (scope.total, scope.matched) == (3, 1)
    return _action(client, "translation.start", **filters)


def _review(client, started, expected):
    _finish(client, started)
    with client.data.entries.scan(scope="source") as rows:
        values = {row.original: row.translation for row in rows}
    assert values["Hello, traveler."] == "旅行者，你好。"
    assert values["Archivist"] == "" and values[expected].startswith("请关")
    return _action(client, "translation.start", mode="polish", strategy="strict", categories=["对话"])


def _show_issues(client, started, expected):
    _finish(client, started)
    quality = _action(client, "translation.quality", result_id=started.result_id)
    assert quality.result_id == started.result_id and quality.reports[0].input == 2
    issues = _action(client, "translation.results", result_id=started.result_id, issues_only=True)
    (issue,) = issues.rows
    assert issue.identity == expected and issue.needs_attention
    assert issue.report_details.review_status == "needs_review"
    assert quality.rows == issues.rows
    state = client.context.snapshot()
    with client.data.entries.scan(scope="source", fields=("identity",)) as rows:
        refs = [row.ref for row in rows if row.identity == issue.identity]
    view = client.ops.workbench.show_results(refs, title="请复核", expected_view=state.view_revision)
    result = view.wait()
    assert result.selected_count == result.count == 1


def _scripts(app, transport):
    def script(callback, *args, **kwargs):
        # A separate script and connection for every step, as in a Codex conversation.
        def invoke():
            with transport.connect(transport.launch_id) as client:
                return callback(client, *args, **kwargs)

        return run_script(app, invoke)

    return script


def _seed_memory(context):
    known = next(row for row in context.collection if row.original == "Hello, traveler.")
    memory = replace(known, translation="旅行者，你好。", stage=1)
    assert dictionary_library(context).save([memory], dictionary_mod_id(context)) == 1


@pytest.mark.llm
@pytest.mark.skipif(
    os.getenv("TRANSBRIDGE_CODEX_WORKBENCH_SMOKE") != "1", reason="Uses local Codex allowance on synthetic text"
)
def test_live_codex_translation_from_the_desktop_sdk(desktop, monkeypatch):
    from transbridge.infra.codex_app_server import list_models

    app, window, transport = desktop
    models = list_models()
    model = next((item for item in models if item.is_default), models[0])
    config = LLMConfig(
        workflow_codex_model=model.model,
        retrieval_enabled=False,
        enable_post_process=False,
        max_concurrent=1,
        term_priority=["dynamic"],
    )
    store_profile_settings(config, "translate")
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda **_: config)
    _seed_memory(window.context)
    script = _scripts(app, transport)
    assert script(_action, "dictionary.apply").applied == 1
    started = script(_action, "translation.start", stages=[0], categories=["对话"])
    assert started.entry_count == 1

    def wait():
        with transport.connect(transport.launch_id) as client:
            _finish(client, started, timeout=150)

    run_script(app, wait, timeout=160)
    result = script(_action, "translation.results", result_id=started.result_id)
    (translated,) = result.rows
    assert translated.original.startswith("Open") and translated.text and translated.applied
    assert window.context.collection.get(translated.identity).translation == translated.text
    assert window.tool_windows.assistant_panel is None
    print(f"TransBridge -> Codex {model.model}: {translated.original} -> {translated.text}")


def test_main_window_dictionary_translate_strict_and_show_issues(desktop, monkeypatch):
    app, window, transport = desktop
    calls = _offline_provider(monkeypatch)
    context = window.context
    preview = window.workbench.preview
    script = _scripts(app, transport)
    files = script(_action, "project.files").files
    assert len(files) == 2
    results = set()
    for file in sorted(files, key=lambda source: not source.is_active):
        if not file.is_active:
            script(_action, "project.switch", key=file.key)
            _wait_until(app, lambda: preview.workbench_surface.paging.query_ready)
            assert not preview.selected_row_entry_keys()
        assert context.active_key == file.key
        _seed_memory(context)
        expected = next(row for row in context.collection if row.original.startswith("Open"))

        translation = script(_translate)
        proofread = script(_review, translation, expected.original)
        script(_show_issues, proofread, expected.identity.serialize())
        results.update((translation.result_id, proofread.result_id))
        assert preview.selected_row_entry_keys() == (expected.identity,)
        assert window.tool_windows.assistant_panel is None

    history = script(_action, "translation.history", ended_only=True)
    assert history.total == 4 and {row.result_id for row in history.rows} == results
    translated = [content for name, content in calls if name == TRANSLATION_OUTPUT_SCHEMA.name]
    assert len(translated) == 2
    assert all("Hello, traveler." not in content and "Archivist" not in content for content in translated)
    assert sum(name == QUALITY_GATE_BATCH_OUTPUT_SCHEMA.name for name, _ in calls) == 2


def test_prefer_incoming_uses_reviewed_revision_and_never_reruns_translation(desktop, monkeypatch):
    app, window, transport = desktop
    calls = _offline_provider(monkeypatch)
    context = window.context
    _seed_memory(context)
    script = _scripts(app, transport)
    job = script(_translate)
    script(_finish, job)
    initial_calls = list(calls)
    entry = next(row for row in context.collection if row.original.startswith("Open"))
    key, incoming = entry.identity, entry.translation
    target = {"result_id": job.result_id, "policy": "prefer_incoming"}

    def manual(text):
        assert context.project_commands.update_entry(key, context.runtime_context, translation=text, stage=3).is_success
        assert context.collection.get(key).translation == text
        return script(lambda client: client.context.snapshot().variant_revision)

    reviewed = manual("First edit")
    for missing in ({"confirmed": True}, {"expected_variant_revision": reviewed}):
        with pytest.raises(tb.WorkbenchError, match="CONFIRMATION_REQUIRED"):
            script(_action, "translation.merge", **target, **missing)
    newer = manual("Later edit")
    with pytest.raises(tb.WorkbenchError, match="核对后"):
        script(_action, "translation.merge", **target, confirmed=True, expected_variant_revision=reviewed)
    assert context.collection.get(key).translation == "Later edit"

    def apply_reviewed(revision):
        status = script(_action, "translation.merge", **target, confirmed=True, expected_variant_revision=revision)
        assert status.merge.applied_count == 1 and status.merge.policy == "prefer_incoming"
        assert context.collection.get(key).translation == incoming

    apply_reviewed(newer)
    apply_reviewed(manual("Another review"))
    assert calls == initial_calls


def test_two_windows_share_task_services_but_cannot_read_merge_or_cancel_each_others_work(
    desktop, tmp_path, monkeypatch
):
    app, first, left = desktop
    waiting, reviewing, release = Event(), Event(), Event()

    def before_reply(schema):
        if schema == TRANSLATION_OUTPUT_SCHEMA and not waiting.is_set():
            waiting.set()
            assert release.wait(15)
        if schema == QUALITY_GATE_BATCH_OUTPUT_SCHEMA:
            reviewing.set()
            assert release.wait(15)

    _offline_provider(monkeypatch, before_reply=before_reply)
    with _window(tmp_path / "other", monkeypatch, app, shared_store=first.context.task_store) as (second, right):
        assert left.launch_id != right.launch_id
        assert first.context.active_project_id != second.context.active_project_id
        assert first.context.task_store is second.context.task_store
        _seed_memory(first.context)
        _seed_memory(second.context)
        one, two = _scripts(app, left), _scripts(app, right)
        try:
            active = one(_translate)
            _wait_until(app, waiting.is_set)
            other = two(_translate)
            two(_finish, other)
            with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
                two(_action, "translation.status", task_id=active.task_id)
            with pytest.raises(tb.WorkbenchError, match="TASK_NOT_FOUND"):
                two(_action, "translation.control", task_id=active.task_id, action="stop")
            with pytest.raises(tb.WorkbenchError, match="TASK_RESULT_UNAVAILABLE"):
                one(_action, "translation.results", result_id=other.result_id)
            with pytest.raises(tb.WorkbenchError, match="TASK_RESULT_MERGE_FAILED"):
                one(_action, "translation.merge", result_id=other.result_id)
            assert one(_action, "translation.history", ended_only=True).total == 0
            assert not any(row.translation for row in first.context.collection if row.original.startswith("Open"))
            review = two(_action, "translation.start", mode="polish", strategy="strict", categories=["对话"])
            _wait_until(app, reviewing.is_set)
            assert set(TaskManager().list_active()) == {active.task_id, review.task_id}
            second.workbench_bridge.close()
            assert not right.started and left.started
            assert one(_action, "translation.status", task_id=active.task_id).status == "running"
        finally:
            release.set()
        one(_finish, active)
        _wait_until(app, lambda: TaskManager().get_status(review.task_id)["status"] == "cancelled")
        history = one(_action, "translation.history", ended_only=True)
        assert [row.result_id for row in history.rows] == [active.result_id]
        assert any(row.translation.startswith("请关") for row in first.context.collection)
