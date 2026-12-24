# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Exercise GUI defaults from a real workbench selection through the persisted assistant reply."""

from dataclasses import replace
from functools import partial
import json
from types import SimpleNamespace

from PyQt6.QtWidgets import QApplication, QMessageBox
import pytest

from tests.smart_assistant.agents.test_agent_loop import call
from tests.ui.fixtures.current_editing import current_project_factory
from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import _AnswerClient, _until
from transbridge.bootstrap.composition import build_runtime
from transbridge.config.llm import LLMConfig
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.infra.llm_usage import UsageAttempt
from transbridge.smart_assistant.request_protocol import COVERAGE_TOOL, ROUTING_TOOL
from transbridge.smart_assistant.skills import SkillRegistry
from transbridge.smart_assistant.tools import register_all
from transbridge.ui.tools.smart_assistant import panel as panel_module
from transbridge.ui.tools.smart_assistant.tool_card import ToolCard

__all__ = ["current_project_factory"]


@pytest.fixture
def desktop(tmp_path, monkeypatch, current_project_factory, request):
    scenario = request.param
    project = current_project_factory([
        TranslationEntry("target", "target", "Sword", "剑", 1, "BOOK:FULL"),
        TranslationEntry("other", "other", "Shield", "盾", 1, "BOOK:FULL"),
    ])
    workbench = project.context
    selected = [] if scenario == "empty" else [workbench.collection.get("target")]
    workbench.workbench_row_selection = SimpleNamespace(is_complete=lambda: True, entries=lambda: tuple(selected))
    config = LLMConfig(
        model="offline-gui", base_url="https://offline.invalid/v1", api_key="fixture-only", max_output_tokens=1024
    )
    monkeypatch.setattr(LLMConfig, "load_from_file", staticmethod(lambda **_kwargs: config))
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
    if scenario == "review":
        directory = tmp_path / "storage" / "assistant" / "agents"
        (directory / "templates").mkdir(parents=True)
        (directory / "models.toml").write_text('[models]\nreview = "offline-review"', encoding="utf-8")
        (directory / "templates" / "tone.toml").write_text('[task]\nservice_id = "review"', encoding="utf-8")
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
        _until(lambda: warnings or (panel.chat.session_ready and panel._workspace.ready()))
        assert not warnings
        binding = panel.chat._request_binding
        _until(
            lambda: binding.context is not None and not binding._accepting and not binding.management._refresh._pending
        )
        assert (binding.context.project_id, binding.context.variant_id) == workbench.active_version_identity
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
            panel.deleteLater()
            if binding is not None:
                binding._queue.shutdown(wait=True)
        runtime.close()
        QApplication.processEvents()


@pytest.fixture
def provider(desktop, monkeypatch):
    assistant = _AnswerClient()
    surfaces, observations, catalogs = [], [], []
    edit = desktop.scenario == "edit"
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
                if messages[-1]["role"] == "user":
                    result = call("query_scoped_entries", {})
                elif messages[-1]["name"] == "query_scoped_entries":
                    (row,) = json.loads(messages[-1]["content"])["entries"]
                    result = call("read_entries", {"entry_keys": [row["entry_key"]]}, "read")
                else:
                    (row,) = json.loads(messages[-1]["content"])["entries"]
                    observations.append((model, row["original"], row["translation"]))
                    finding = {"reason": "核实", "evidence_ids": [row["evidence_id"]]}
                    if edit:
                        finding["suggestion"] = "长剑"
                    result = call("finish_agent", {"findings": [finding], "gaps": []}, "finish")
            return replace(result, usage=attempt.finish())
        if ROUTING_TOOL in names:
            # The live selection changes after ingress, before execution gets its grant.
            desktop.selected[:] = [other]
            routed = assistant.chat_stream_with_tools(messages, max_tokens, tools, chunk_callback, purpose=purpose)
            if edit:
                routed.tool_calls[0].arguments["directives"][0]["items"][0]["kind"] = "execution"
            return routed
        elif names:
            surfaces.append(names)
            state = next(
                json.loads(m["content"])["decision_context"]
                for m in reversed(messages)
                if '"kind":"request_decision_context"' in m.get("content", "")
            )
            catalogs.append(state)
            if desktop.scenario in {"review", "edit"} and len(surfaces) == 1 and "delegate_agents" in names:
                tasks = [
                    {"goal": goal, "item_ids": ["answer"], "tools": ["query_scoped_entries", "read_entries"]}
                    for goal in (("术语",) if edit else ("术语", "语气"))
                ]
                if not edit:
                    tasks[1]["template"] = "tone"
                return call("delegate_agents", {"tasks": tasks}, "delegate")
            if edit:
                assert "edit_translation" in names
                return call("edit_translation", {"entry_id": "target", "new_translation": "长剑"}, "edit")
            if desktop.scenario == "review" and len(surfaces) > 1:
                refs = [{"run_id": r["run_id"], "version": r["version"], "index": 0} for r in state["agents"]]
                return call(
                    COVERAGE_TOOL,
                    {
                        "item_ids": ["answer"],
                        "dispositions": {"answer": "answered"},
                        "finding_refs": refs,
                        "answer": "已核对选区",
                    },
                    "answer",
                )
        return assistant.chat_stream_with_tools(messages, max_tokens, tools, chunk_callback, purpose=purpose)

    def provider(*, model, **_kwargs):
        return SimpleNamespace(model=model, chat_stream_with_tools=partial(offline, model), cancel=lambda: None)

    monkeypatch.setattr("transbridge.infra.llm_client.OpenAICompatibleClient", provider)
    return SimpleNamespace(surfaces=surfaces, observations=observations, catalogs=catalogs)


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
    assert {t["name"] for t in catalogs[0]["investigation_templates"]} == {"tone"}
    assert "review" in catalogs[0]["investigation_services"]
    assert service.agent_runtime.edits_enabled and service.agent_runtime.projects is not None
    assert [d.status for d in request.dispatches] == ["completed", "completed"]
    assert sorted(observations) == [("offline-gui", "Sword", "剑"), ("offline-review", "Sword", "剑")]
    assert len(service.state(binding.context)["agent_usage"]) == 6


@pytest.mark.parametrize("desktop", ["edit"], indirect=True)
def test_gui_delegated_edit_uses_the_captured_workbench_baseline_for_the_card(desktop, provider, monkeypatch):
    register_all()
    chat = desktop.chat
    chat.send_user_message("检查选中对话的术语，核实后修改译文")

    def card():
        return next((w for w in chat._message_list._owned_widgets if isinstance(w, ToolCard)), None)

    _until(lambda: card() is not None, timeout=15, diagnostic=lambda: (provider.surfaces, provider.observations))
    confirmation = card()
    assert confirmation._step["tool"] == "edit_translation"
    _until(confirmation._exec_btn.isEnabled, diagnostic=lambda: confirmation._preview._summary.text())
    assert "edit_translation" not in provider.surfaces[0]
    assert "edit_translation" in provider.surfaces[-1]
    assert "get_visible_entries" not in provider.surfaces[-1]
    assert provider.observations == [("offline-gui", "Sword", "剑")]
    (row,) = confirmation._preview._rows
    assert (row.before, row.after) == ("剑", "长剑") and "核实" in row.detail
    assert desktop.project.context.collection.get("target").translation == "剑"
    state = desktop.service.state(desktop.binding.context)
    (request,) = desktop.service.requests(state)
    assert not request.effects
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    confirmation._exec_btn.click()

    def current():
        return desktop.service.requests(desktop.service.state(desktop.binding.context))[0]

    _until(
        lambda: current().terminal,
        timeout=12,
        diagnostic=lambda: (confirmation._result_label.toolTip(), current(), provider.surfaces),
    )
    saved = current()
    assert saved.status == "completed", saved.effects
    (effect,) = saved.effects
    assert effect.status == "succeeded"
    assert json.loads(effect.receipt)["result"]["data"]["finding_refs"][0]["run_id"] == request.dispatches[0].run_id
    entries = desktop.project.aggregate.snapshot().entries
    assert {row.entry_key.local_key: row.translation for row in entries} == {"target": "长剑", "other": "盾"}
    assert desktop.project.context.collection.get("target").translation == "长剑"
    assert desktop.project.context.collection.get("other").translation == "盾"
    _until(lambda: desktop.binding.admission is None and not desktop.binding._accepting)
    assert not desktop.binding._user_stopped
    desktop.binding.undo.request(saved.request_id)
    _until(lambda: desktop.project.context.collection.get("target").translation == "剑")
    _until(lambda: not desktop.binding._accepting)
    entries = desktop.project.aggregate.snapshot().entries
    assert {row.entry_key.local_key: row.translation for row in entries} == {"target": "剑", "other": "盾"}
