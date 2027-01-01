"""Use real admission, request workers and local persistence with two offline providers."""

from dataclasses import replace
import json
from types import SimpleNamespace
from uuid import uuid4

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
import pytest

from tests.config.preset_support import investigation_presets
from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import _requests, _until
from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.assistant_requests.session_models import load_models, select_model
from transbridge.application.contracts import RequestContext
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.smart_assistant.request_protocol import ROUTING_TOOL
from transbridge.ui.tools.smart_assistant.panel import SmartAssistantPanel

pytest_plugins = ["tests.ui.tools.smart_assistant.test_request_lifecycle_panel"]


@pytest.fixture
def configured(environment, tmp_path, monkeypatch):
    store = investigation_presets(tmp_path, window=64000)
    calls = []

    def create(config):
        class OfflineClient:
            model = config.model

            def chat_stream_with_tools(self, messages, max_tokens, tools, chunk_callback, **options):
                account = "b" if config.model == "proof-test" else "a"
                assert config.api_key == f"local-only-{account}"
                assert config.base_url == f"https://{account}.test/v1"
                calls.append((config.model, [t.name for t in tools], json.dumps(messages, ensure_ascii=False)))
                return environment.client.chat_stream_with_tools(messages, max_tokens, tools, chunk_callback, **options)

            def cancel(self):
                environment.client.cancel()

        return OfflineClient()

    monkeypatch.setattr("transbridge.infra.llm_client.create_llm_client", create)
    combo = environment.binding.models
    combo.store = store
    combo.refresh()
    _until(lambda: combo.currentText().endswith("精校"))
    return combo, calls


def test_rapid_switches_capture_model_before_admission_and_isolate_accounts(environment, configured):
    combo, calls = configured
    chat = environment.panel.chat
    assert chat.send_user_message("精校内容甲")
    QTest.keyClick(combo, Qt.Key.Key_Up)
    assert combo.currentData().name == "快速"
    assert chat.send_user_message("快速内容乙")
    QTest.keyClick(combo, Qt.Key.Key_Down)
    assert combo.currentData().name == "精校"
    assert chat.send_user_message("精校内容丙")
    _until(lambda: len(_requests(environment)) == 3 and all(r.terminal for r in _requests(environment)), timeout=12)
    assert [model for model, tools, _ in calls if ROUTING_TOOL in tools] == ["proof-test", "quick-test", "proof-test"]
    assert len(calls) == 6
    for model, _, payload in calls:
        if model == "proof-test":
            assert "快速内容乙" not in payload
        else:
            assert "精校内容甲" not in payload and "精校内容丙" not in payload
        assert "local-only" not in payload and "global-only" not in payload
    assert [r.model_binding.name for r in _requests(environment)] == ["精校", "快速", "精校"]
    assert len([m for m in chat._conversation.get_transcript() if m["role"] == "user"]) == 3


def test_session_keeps_selection_without_dispatch_and_rejects_stale_window(environment, configured):
    combo, calls = configured
    service, context = environment.service, environment.binding.context
    catalog = combo.store.catalog()
    stale = load_models(service, context, catalog)
    QTest.keyClick(combo, Qt.Key.Key_Up)
    _until(lambda: combo.capture().done())
    with pytest.raises(RequestError, match="MODEL_SELECTION_CHANGED"):
        select_model(service, context, stale, stale.choices[-1])
    assert load_models(service, context, catalog).capture().name == "快速"
    assert combo.store.catalog().default_id == stale.selected.preset_id
    environment.panel._on_create_session("另一个会话")
    _until(lambda: environment.binding.context != context and combo.currentText() == "精校")
    environment.panel._on_switch_session(context.session_id)
    _until(lambda: environment.binding.context == context and combo.currentText() == "快速")
    assert calls == []


def test_changed_preset_is_not_replaced_by_default_on_reload(environment, configured):
    combo, calls = configured
    QTest.keyClick(combo, Qt.Key.Key_Up)
    _until(lambda: combo.capture().done())
    directory = combo.store.load()
    choice = next(p for p in directory.presets if p.name == "快速")
    combo.store.save(replace(choice, enabled=False), expected_revision=directory.revision)
    combo.refresh()
    _until(lambda: combo.currentIndex() == -1)
    assert not environment.panel._header.model_configured
    assert calls == []


def test_smaller_window_rejects_oversize_material_without_clearing_local_history(environment, configured):
    combo, calls = configured
    directory = combo.store.load()
    choice = next(p for p in directory.presets if p.name == "快速")
    combo.store.save(replace(choice, assistant_context_window=1024), expected_revision=directory.revision)
    revision = combo.store.catalog().choices[0].revision
    combo.refresh()
    _until(lambda: combo.itemData(0).revision == revision)
    QTest.keyClick(combo, Qt.Key.Key_Up)
    assert environment.panel.chat.send_user_message("长文" * 2500)
    binding = environment.binding
    _until(lambda: environment.service.state(binding.context).get("ingress", [{}])[0].get("status") == "rejected")
    assert not calls
    assert any("长文" in entry["content"] for entry in environment.panel.chat._conversation.get_transcript())


def test_failed_input_can_retry_with_original_model_after_a_switch(environment, configured, monkeypatch):
    combo, calls = configured
    binding = environment.binding
    original = environment.service.accept_input

    def unavailable(*args, **kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr(environment.service, "accept_input", unavailable)
    environment.panel.chat.set_input("保留我的草稿")
    environment.panel.chat._on_send()
    _until(lambda: bool(binding.inputs.failures.get(binding.context.session_id)))
    failure = binding.inputs.failures[binding.context.session_id][0]
    assert failure.text == "保留我的草稿" and calls == []
    QTest.keyClick(combo, Qt.Key.Key_Up)
    monkeypatch.setattr(environment.service, "accept_input", original)
    assert binding.inputs.submit(failure.text, _recovery=failure)
    _until(lambda: _requests(environment) and _requests(environment)[0].terminal)
    assert [model for model, _, _ in calls] == ["proof-test", "proof-test"]
    assert combo.currentData().name == "快速"


def test_switch_while_routing_and_after_failure_does_not_redirect_execution(environment, configured):
    combo, calls = configured
    environment.client.hold_first_routing = True
    environment.client.fail_goal = "检查称呼"
    assert environment.panel.chat.send_user_message("检查称呼")
    _until(environment.client.first_routing_started.is_set)
    QTest.keyClick(combo, Qt.Key.Key_Up)
    _until(lambda: combo.capture().done())
    assert combo.currentData().name == "快速" and len(calls) == 1
    environment.client.routing_release.set()
    _until(lambda: _requests(environment) and _requests(environment)[0].pause_reasons)
    environment.client.fail_goal = None
    environment.binding.control(_requests(environment)[0].request_id, "resume")
    _until(lambda: _requests(environment)[0].terminal)
    assert [model for model, _, _ in calls] == ["proof-test"] * 3
    assert combo.currentData().name == "快速"


def test_queued_input_before_model_delete_is_not_sent_to_replacement(environment, configured):
    combo, calls = configured
    binding = environment.binding
    service, context = environment.service, binding.context
    reference = combo.capture().result().capture()
    service.accept_input(context, "尚未发送的内容", selection={}, model_binding=reference)
    directory = combo.store.load()
    combo.store.delete(reference.preset_id, replacement_id="", expected_revision=directory.revision)
    binding.wake()
    _until(lambda: service.state(context)["ingress"][0]["status"] == "rejected")
    _until(lambda: combo.currentIndex() == -1)
    assert not calls
    QTest.keyClick(combo, Qt.Key.Key_Down)
    assert combo.currentData().name == "快速"
    assert environment.panel.chat.send_user_message("另一个问题")
    _until(lambda: _requests(environment) and _requests(environment)[0].terminal)
    assert all(model == "quick-test" and "尚未发送的内容" not in msg for model, _, msg in calls)


def test_deleted_account_leaves_other_queued_model_runnable(environment, configured):
    combo, calls = configured
    binding = environment.binding
    service, context = environment.service, binding.context
    selected = combo.capture().result()
    first = selected.capture()
    second = selected.models.choices[0]
    service.accept_input(context, "失效账户", selection={}, model_binding=first)
    service.accept_input(context, "独立问题", selection={}, model_binding=second)
    combo.store.delete(first.preset_id, replacement_id="", expected_revision=combo.store.load().revision)
    binding.wake()
    _until(lambda: _requests(environment) and _requests(environment)[0].terminal)
    assert [item["status"] for item in service.state(context)["ingress"]] == ["rejected", "applied"]
    assert len(calls) == 2
    assert all(model == "quick-test" and "失效账户" not in msg for model, _, msg in calls)


@pytest.mark.parametrize("prepared", [False, True])
def test_restart_resolves_admitted_turns(environment, configured, tmp_path, monkeypatch, prepared):
    combo, calls = configured
    binding = environment.binding
    context = binding.context
    binding.set_active(False)
    for key, text in (
        (Qt.Key.Key_Up, "甲项术语"),
        (Qt.Key.Key_Down, "乙项语气"),
        (Qt.Key.Key_Up, "丙项称呼"),
    ):
        QTest.keyClick(combo, key)
        assert environment.panel.chat.send_user_message(text)
    _until(lambda: not binding.is_processing and len(environment.service.state(context).get("ingress", ())) == 3)
    if prepared:
        assert environment.service.prepare_batch(context).model_binding.name == "快速"
    assert not calls
    environment.panel.dispose()
    store = combo.store
    monkeypatch.setattr("transbridge.ui.tools.smart_assistant.request_binding.ModelPresetStore", lambda: store)
    reopened = build_persistence_v2_services(
        tmp_path / "storage", id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "2026-09-12T10:01:00Z"
    )
    panel = SmartAssistantPanel(
        SimpleNamespace(),
        session_commands=reopened.gui_session_commands,
        session_projection=reopened.session_projection,
        runtime_context=RequestContext("owner"),
    )
    try:
        service = reopened.gui_session_commands.assistant_requests

        def all_finished():
            requests = service.requests(service.state(context))
            return len(requests) == 3 and all(r.terminal for r in requests)

        _until(all_finished, timeout=16)
        assert panel.chat.request_activity.models.currentText() == "快速"
        routes = [model for model, tools, _ in calls if ROUTING_TOOL in tools]
        assert routes == ["quick-test", "proof-test", "quick-test"]
        assert len(calls) == 6
        assert len([m for m in panel.chat._conversation.get_transcript() if m["role"] == "user"]) == 3
    finally:
        panel.dispose()
        panel.deleteLater()
        reopened.close()
