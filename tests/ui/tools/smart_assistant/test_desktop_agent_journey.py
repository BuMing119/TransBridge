# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise GUI defaults from a real workbench selection through the persisted assistant reply."""

from dataclasses import replace
from functools import partial
import json
from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox
import pytest

from tests.config.preset_support import investigation_presets
from tests.smart_assistant.agents.test_agent_loop import call
from tests.ui.fixtures.current_editing import current_project_factory
from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import _AnswerClient, _until
from transbridge.application.assistant_requests.agent_findings import read_agent_findings
from transbridge.bootstrap.composition import build_runtime
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.infra.llm_usage import UsageAttempt
from transbridge.smart_assistant.request_protocol import COVERAGE_TOOL, ROUTING_TOOL
from transbridge.smart_assistant.skills import SkillRegistry
from transbridge.smart_assistant.tools import register_all
from transbridge.ui.tools.smart_assistant import panel as panel_module
from transbridge.ui.tools.smart_assistant.tool_card import ToolCard

__all__ = ["current_project_factory"]


@pytest.fixture
def desktop(tmp_path, monkeypatch, current_project_factory, request, own_window):
    scenario = request.param
    project = current_project_factory([
        TranslationEntry("target", "target", "Sword", "剑", 1, "BOOK:FULL"),
        TranslationEntry("other", "other", "Shield", "盾", 1, "BOOK:FULL"),
    ])
    workbench = project.context
    selected = [] if scenario == "empty" else [workbench.collection.get("target")]
    if scenario == "presets":
        selected.append(workbench.collection.get("other"))
    workbench.workbench_row_selection = SimpleNamespace(is_complete=lambda: True, entries=lambda: tuple(selected))
    store = investigation_presets(tmp_path, window=64000)
    monkeypatch.setattr("transbridge.ui.tools.smart_assistant.request_binding.ModelPresetStore", lambda: store)
    monkeypatch.setattr("transbridge.config.paths.get_data_dir", lambda: tmp_path / "assistant")
    monkeypatch.setattr("transbridge.config.paths.get_config_file_path", lambda: tmp_path / "test.ini")
    monkeypatch.setattr(
        "transbridge.ui.tools.smart_assistant.chat_widget.QSettings",
        lambda *_args: SimpleNamespace(value=lambda _key, default, **_kwargs: default),
    )
    monkeypatch.setattr(SkillRegistry, "_skills", {})
    monkeypatch.setattr(panel_module, "set_window_app_user_model_id", lambda *_args: False)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, text, *_args: warnings.append((title, text)))
    settings = {
        "entrypoint": "gui",
        "persistence_v2_root": tmp_path / "storage",
        "ui_config_path": tmp_path / "prefs.json",
        "translation_memory_root": tmp_path / "memory",
    }
    if scenario == "disabled":
        settings["assistant_agents_enabled"] = False
    runtime = build_runtime(settings)
    commands = runtime.use_cases.resolve("gui_session_commands")
    # This fixture's workbench owns the test project lifecycle, not the empty application store.
    commands.assistant_requests.undo.projects = project.harness.service
    panel = None
    try:
        panel = panel_module.SmartAssistantPanel(
            workbench,
            session_commands=commands,
            session_projection=runtime.use_cases.resolve("session_projection"),
            runtime_context=workbench.runtime_context,
        )
        own_window(panel)
        _until(lambda: warnings or (panel.chat.session_ready and panel._workspace.ready()))
        assert not warnings
        binding = panel.chat._request_binding
        _until(
            lambda: binding.context is not None and not binding._accepting and not binding.management._refresh._pending
        )
        assert (binding.context.project_id, binding.context.variant_id) == workbench.active_version_identity
        _until(lambda: binding.models.currentText() == "精校")
        yield SimpleNamespace(
            scenario=scenario,
            chat=panel.chat,
            service=commands.assistant_requests,
            binding=binding,
            selected=selected,
            project=project,
        )
        assert not warnings
    finally:
        if panel is not None:
            binding = panel.chat._request_binding
            panel.dispose()
            if binding is not None:
                binding._queue.shutdown(wait=True)
        runtime.close()
        QApplication.processEvents()


@pytest.fixture
def provider(desktop, monkeypatch):
    assistant = _AnswerClient()
    surfaces, observations, catalogs, foreground = [], [], [], []
    edit = desktop.scenario in {"edit", "manual"}
    presets = desktop.scenario == "presets"
    interrupt = {"timeout": TimeoutError, "denied": PermissionError}.get(desktop.scenario)
    other = desktop.project.context.collection.get("other")

    def offline(
        model,
        messages,
        max_tokens,
        tools,
        chunk_callback,
        *,
        send_permit=None,
        usage_callback=None,
        purpose="execution",
    ):
        names = {tool.name for tool in tools}
        if purpose == "delegation":
            attempt = UsageAttempt("openai", model, purpose, usage_callback)
            with send_permit(attempt):
                if interrupt and json.loads(messages[1]["content"])["goal"] == "语气":
                    attempt.finish(outcome="failed")
                    raise interrupt("synthetic internal details")
                if messages[-1]["role"] == "user":
                    result = call("query_scoped_entries", {})
                elif messages[-1]["name"] == "query_scoped_entries":
                    rows = json.loads(messages[-1]["content"])["entries"]
                    result = call("read_entries", {"entry_keys": [row["entry_key"] for row in rows]}, "read")
                else:
                    rows = json.loads(messages[-1]["content"])["entries"]
                    if presets:
                        goal = json.loads(messages[1]["content"])["goal"]
                        expected = "Sword" if goal == "术语" else "Shield"
                        row = next(item for item in rows if item["original"] == expected)
                    else:
                        (row,) = rows
                    observations.append((model, row["original"], row["translation"]))
                    finding = {"reason": "核实", "evidence_ids": [row["evidence_id"]]}
                    if edit or presets:
                        finding["suggestion"] = "长剑" if row["original"] == "Sword" else "盾牌"
                    result = call("finish_agent", {"findings": [finding], "gaps": []}, "finish")
                if presets:
                    attempt.observe({"prompt_tokens": 7, "completion_tokens": 3}, final=True)
            return replace(result, usage=attempt.finish())
        foreground.append(model)
        if ROUTING_TOOL in names:
            # The live selection changes after ingress, before execution gets its grant.
            if not presets:
                desktop.selected[:] = [other]
            routed = assistant.chat_stream_with_tools(messages, max_tokens, tools, chunk_callback, purpose=purpose)
            if edit:
                routed.tool_calls[0].arguments["directives"][0]["items"][0]["kind"] = "execution"
            if presets and catalogs:
                (parent,) = json.loads(messages[-1]["content"])["requests"]
                directive = routed.tool_calls[0].arguments["directives"][0]
                directive.update(
                    action="FOLLOW_UP", target_id=parent["request_id"], expected_revision=parent["revision"]
                )
                directive["items"][0].update(item_id="edit", kind="execution")
            return routed
        elif names:
            surfaces.append(names)
            state = next(
                json.loads(m["content"])["decision_context"]
                for m in reversed(messages)
                if '"kind":"request_decision_context"' in m.get("content", "")
            )
            catalogs.append(state)
            if len(surfaces) == 1 and "delegate_agents" in names:
                tasks = [
                    {"goal": goal, "item_ids": ["answer"], "tools": ["query_scoped_entries", "read_entries"]}
                    for goal in (("术语",) if edit else ("术语", "语气"))
                ]
                if presets:
                    options = {row["name"]: row["key"] for row in state["investigation_services"]}
                    for task in tasks:
                        task["service_id"] = options["快速" if task["goal"] == "术语" else "精校"]
                return call("delegate_agents", {"tasks": tasks}, "delegate")
            if edit:
                assert "edit_translation" in names
                return call("edit_translation", {"entry_id": "target", "new_translation": "长剑"}, "edit")
            if presets and state["purpose"] == "execute":
                assert "delegate_agents" not in names and "edit_translation" in names
                (source,) = state["investigation_edits"]["sources"]
                page = next((m for m in messages if m.get("name") == "read_agent_result"), None)
                if page is None:
                    return call("read_agent_result", {**source, "offset": 0, "limit": 2000}, "page")
                (row,) = json.loads(json.loads(page["content"])["text"])
                assert row.pop("index") == 0
                return call("edit_translation", row, "edit")
            if (interrupt or desktop.scenario in {"review", "presets"}) and len(surfaces) > 1:
                refs = [
                    {"run_id": r["run_id"], "version": r["version"], "index": 0}
                    for r in state["agents"]
                    if r.get("count")
                ]
                return call(
                    COVERAGE_TOOL,
                    {
                        "item_ids": ["answer"],
                        "dispositions": {"answer": "answered"},
                        "finding_refs": refs,
                        "answer": "术语已核对，语气检查未完成。" if interrupt else "已核对选区",
                    },
                    "answer",
                )
        return assistant.chat_stream_with_tools(messages, max_tokens, tools, chunk_callback, purpose=purpose)

    def provider(*, model, **_kwargs):
        return SimpleNamespace(model=model, chat_stream_with_tools=partial(offline, model), cancel=lambda: None)

    monkeypatch.setattr("transbridge.infra.llm_client.OpenAICompatibleClient", provider)
    return SimpleNamespace(surfaces=surfaces, observations=observations, catalogs=catalogs, foreground=foreground)


@pytest.mark.parametrize("desktop", ["empty", "disabled", "review"], indirect=True)
def test_gui_defaults_follow_the_saved_selection_through_report(desktop, provider):
    service, binding = desktop.service, desktop.binding
    surfaces, observations, catalogs = provider.surfaces, provider.observations, provider.catalogs
    desktop.chat.send_user_message("检查选中对话的术语和语气，先给报告")

    def requests():
        return service.requests(service.state(binding.context))

    _until(
        lambda: requests() and requests()[0].terminal,
        timeout=15,
        diagnostic=lambda: (surfaces, requests(), observations),
    )
    (request,) = requests()
    assert request.status == "completed" and not request.effects
    controls = {"delegate_agents", "send_message", "resume_agent"}
    if desktop.scenario != "review":
        assert controls.isdisjoint(surfaces[0])
        assert not any(key.startswith("investigation_") for key in catalogs[0])
        assert not request.dispatches and not observations
        return
    assert controls <= surfaces[0]
    assert all("edit_translation" not in names for names in surfaces)
    assert "investigation_templates" not in catalogs[0]
    assert service.agent_runtime.edits_enabled and service.agent_runtime.projects is not None
    assert [d.status for d in request.dispatches] == ["completed", "completed"]
    assert observations == [("proof-test", "Sword", "剑")] * 2
    assert len(service.state(binding.context)["agent_usage"]) == 6


@pytest.mark.parametrize("desktop", ["denied", "timeout"], indirect=True)
def test_one_interrupted_check_retains_independent_result(desktop, provider):
    service, context = desktop.service, desktop.binding.context
    desktop.chat.send_user_message("先检查术语和语气并给报告")

    def requests():
        return service.requests(service.state(context))

    _until(lambda: requests() and requests()[0].terminal, timeout=30, diagnostic=requests)
    (request,) = requests()
    assert request.status == "completed" and not request.effects
    assert [d.status for d in request.dispatches] == ["completed", "failed"]
    assert provider.observations == [("proof-test", "Sword", "剑")]
    report = read_agent_findings(service, context, request.request_id)
    assert report.coverage[0]["finding_count"] == 1 and not report.executable
    assert any("语气" in gap for gap in report.gaps)
    assert "synthetic internal details" not in str(report.gaps)


def _start_preset_check(desktop, provider):
    chat = desktop.chat
    combo = desktop.binding.models
    QTest.keyClick(combo, Qt.Key.Key_Up)
    QTest.keyClick(combo, Qt.Key.Key_Down)
    _until(lambda: combo.capture().done())
    assert combo.currentText() == "精校" and not provider.foreground
    assert chat.send_user_message("检查选中台词，术语用快速，语气用精校，先给报告")
    service, context = desktop.service, desktop.binding.context

    def reported():
        requests = service.requests(service.state(context))
        return requests and requests[0].terminal and desktop.binding.admission is None

    _until(reported, timeout=30, diagnostic=lambda: (provider.surfaces, service.requests(service.state(context))))
    state = service.state(context)
    (parent,) = service.requests(state)
    assert parent.status == "completed" and not parent.effects
    assert parent.model_binding.name == "精校"
    assert [d.delegation.model_display_name for d in parent.dispatches] == ["快速", "精校"]
    assert sorted(provider.observations) == [("proof-test", "Shield", "盾"), ("quick-test", "Sword", "剑")]
    charges = list(state["agent_usage"].values())
    assert sum(row["charged_tokens"] for row in charges) == 60
    for dispatch in parent.dispatches:
        assert sum(row["charged_tokens"] for row in charges if row["run_id"] == dispatch.run_id) == 30
    assert not any(isinstance(w, ToolCard) for w in chat._message_list._owned_widgets)
    return parent


@pytest.mark.parametrize("desktop", ["edit", "presets", "manual"], indirect=True)
def test_gui_delegated_edit_uses_the_captured_workbench_baseline_for_the_card(desktop, provider, monkeypatch):
    register_all()
    chat = desktop.chat
    presets = desktop.scenario == "presets"
    questions = []

    def accept_question(*args):
        questions.append(args)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", accept_question)
    if presets:
        parent = _start_preset_check(desktop, provider)
        assert chat.send_user_message("术语直接改，称呼先别动")
    else:
        chat.send_user_message("检查选中对话的术语，核实后修改译文")

    def card():
        return next((w for w in chat._message_list._owned_widgets if isinstance(w, ToolCard)), None)

    _until(
        lambda: card() is not None,
        timeout=30,
        diagnostic=lambda: (
            provider.surfaces,
            provider.observations,
            desktop.service.state(desktop.binding.context)["requests"],
        ),
    )
    confirmation = card()
    assert confirmation._step["tool"] == "edit_translation"
    _until(confirmation._exec_btn.isEnabled, diagnostic=lambda: confirmation._preview._summary.text())
    assert "edit_translation" not in provider.surfaces[0]
    assert "edit_translation" in provider.surfaces[-1]
    assert "get_visible_entries" not in provider.surfaces[-1]
    if not presets:
        assert provider.observations == [("proof-test", "Sword", "剑")]
    (row,) = confirmation._preview._rows
    assert (row.before, row.after) == ("剑", "长剑") and "核实" in row.detail
    assert desktop.project.context.collection.get("target").translation == "剑"
    state = desktop.service.state(desktop.binding.context)
    request = desktop.service.requests(state)[-1]
    assert not request.effects
    if desktop.scenario == "manual":
        app = desktop.project.context
        assert app.update_projected_entry(
            app.collection.get("target").identity,
            translation="用户改译",
            stage=1,
            expected_project_revision=app.project_revision,
            expected_variant_revision=app.variant_revision,
            expected_variant_ref=desktop.project.variant_ref,
        ).is_success
    confirmation._exec_btn.click()

    def current():
        return desktop.service.requests(desktop.service.state(desktop.binding.context))[-1]

    if desktop.scenario == "manual":
        _until(lambda: current().effects and current().effects[-1].status == "failed", timeout=15, diagnostic=current)
        assert desktop.project.context.collection.get("target").translation == "用户改译"
        assert not any(e.status == "succeeded" for e in current().effects)
        return
    _until(
        lambda: current().terminal,
        timeout=12,
        diagnostic=lambda: (confirmation._result_label.toolTip(), current(), provider.surfaces),
    )
    saved = current()
    assert saved.status == "completed", saved.effects
    (effect,) = saved.effects
    assert effect.status == "succeeded"
    expected = (parent if presets else request).dispatches[0].run_id
    assert json.loads(effect.receipt)["result"]["data"]["finding_refs"][0]["run_id"] == expected
    if presets:
        assert set(provider.foreground) == {"proof-test"} and len(provider.observations) == 2
        assert desktop.service.requests(desktop.service.state(desktop.binding.context))[0] == parent
        assert len([w for w in chat._message_list._owned_widgets if isinstance(w, ToolCard)]) == 1
    entries = desktop.project.aggregate.snapshot().entries
    assert {row.entry_key.local_key: row.translation for row in entries} == {"target": "长剑", "other": "盾"}
    assert desktop.project.context.collection.get("target").translation == "长剑"
    assert desktop.project.context.collection.get("other").translation == "盾"
    _until(lambda: desktop.binding.admission is None and not desktop.binding._accepting)
    assert not desktop.binding._user_stopped
    assert not questions
    desktop.binding.undo.request(saved.request_id)
    _until(lambda: desktop.project.context.collection.get("target").translation == "剑")
    _until(lambda: not desktop.binding._accepting)
    entries = desktop.project.aggregate.snapshot().entries
    assert {row.entry_key.local_key: row.translation for row in entries} == {"target": "剑", "other": "盾"}
