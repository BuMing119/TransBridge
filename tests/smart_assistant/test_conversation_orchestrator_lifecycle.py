from __future__ import annotations

import os
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from transbridge.infra.llm_tool_calling import LlmToolCall, LlmTurn
from transbridge.smart_assistant.context_budget import budget_for_config
from transbridge.smart_assistant.conversation_orchestrator import (
    ConversationOrchestrator,
    _smart_assistant_max_tokens,
)

_APP = QApplication.instance() or QApplication([])


@pytest.mark.parametrize(("configured", "expected"), [(0, 4096), (900, 900)])
def test_anthropic_assistant_reserves_its_effective_output_limit(configured, expected) -> None:
    config = type("Config", (), {"provider": "anthropic", "max_output_tokens": configured})()
    request_limit = _smart_assistant_max_tokens(config)
    assert request_limit == budget_for_config(config, request_limit).output_reserve == expected


def test_openai_automatic_output_retains_a_local_context_reserve() -> None:
    config = type("Config", (), {"provider": "openai_compatible", "max_output_tokens": 0})()
    assert _smart_assistant_max_tokens(config) == 0
    assert budget_for_config(config, 0).output_reserve == 4096


def test_main_model_rechecks_account_and_material_on_each_provider_attempt(tmp_path, monkeypatch):
    from tests.config.preset_support import investigation_presets
    from transbridge.application.assistant_requests.models import ModelBinding
    from transbridge.config.model_presets import ModelPresetError
    from transbridge.smart_assistant.main_model import MainModel, resolve_model

    store = investigation_presets(tmp_path)
    reference = ModelBinding.capture(store.catalog().choices[0])
    sent = []

    class Client:
        def chat_stream_with_tools(self, messages, max_tokens, tools, chunk_callback, *, send_permit):
            with send_permit(None):
                sent.append("first")
            store.delete(reference.preset_id, expected_revision=store.load().revision)
            with send_permit(None):
                sent.append("retry")

    monkeypatch.setattr("transbridge.infra.llm_client.create_llm_client", lambda config: Client())
    model = MainModel(reference, resolve_model(store, reference), store, lambda: None, None)
    client = model.client(model.config)

    def revoked():
        raise PermissionError("removed")

    model.verify_material = revoked
    with pytest.raises(PermissionError):
        client.chat([], max_tokens=50)
    assert not sent
    model.verify_material = None
    with pytest.raises(ModelPresetError):
        client.chat([], max_tokens=50)
    assert sent == ["first"]


class _Conversation:
    def __init__(self) -> None:
        self.assistant_messages: list[str] = []
        self.assistant_turns: list[LlmTurn] = []

    def get_history(self) -> list[dict]:
        return [{"role": "system", "content": "ready"}]

    def get_transcript(self) -> list[dict]:
        return [dict(message, message_id=str(index)) for index, message in enumerate(self.get_history())]

    def add_assistant(self, text: str) -> None:
        self.assistant_messages.append(text)

    def add_assistant_turn(self, turn: LlmTurn) -> None:
        self.assistant_turns.append(turn)

    def close_pending_tool_calls(self, _reason: str) -> int:
        return 0


class _Worker:
    instances: list[_Worker] = []

    def __init__(self, client, messages, max_tokens=None, tools=None, *, purpose="execution") -> None:
        self.on_chunk = None
        self.on_finished = None
        self.on_error = None
        self.on_token_usage = None
        self.alive = False
        self.cancelled = False
        self.join_timeout = None
        self.__class__.instances.append(self)

    def start(self) -> None:
        self.alive = True

    def is_alive(self) -> bool:
        return self.alive

    def cancel(self) -> None:
        self.cancelled = True

    def join(self, timeout=None) -> None:
        self.join_timeout = timeout
        self.alive = False


def _orchestrator(monkeypatch):
    _Worker.instances.clear()
    monkeypatch.setattr("transbridge.smart_assistant.chat_worker.ChatWorker", _Worker)
    conversation = _Conversation()
    parsed: list[dict] = []
    chunks: list[str] = []
    systems: list[str] = []
    value = ConversationOrchestrator(
        ctx=object(),
        conversation_manager=conversation,
        tool_execution_handler=object(),
        on_system_message=systems.append,
        on_streaming_flush=lambda text, bubble, dirty: chunks.append(text),
        on_response_parsed=parsed.append,
    )
    value._get_llm_client = lambda: object()
    return value, conversation, parsed, chunks, systems


def test_round_preparation_uses_complete_transcript_beyond_twenty_turns(monkeypatch) -> None:
    from transbridge.smart_assistant.conversation_manager import ConversationManager

    value, _, _, _, systems = _orchestrator(monkeypatch)
    conversation = ConversationManager()
    conversation.add_system("ready")
    for index in range(25):
        conversation.add_user(f"question {index}", message_id=f"user-{index}")
        conversation.add_assistant(f"answer {index}")
    value._conversation = conversation
    try:
        value.start_round()
        assert not systems
        assert value._round_messages == conversation.get_transcript()
        assert value._round_messages[1]["message_id"] == "user-0"
        assert len(value._round_messages) == 51
    finally:
        value.shutdown(wait=True, timeout=0.1)


@pytest.mark.parametrize("stage", ["configuration", "streaming", "worker"])
def test_synchronous_startup_failure_terminates_attempt_without_details(monkeypatch, stage):
    value, _, _, _, systems = _orchestrator(monkeypatch)

    def fail(*_args):
        raise RuntimeError("private diagnostic 401 network")

    if stage == "configuration":
        value._get_llm_client = fail
    elif stage == "streaming":
        value._on_streaming_bubble_factory = fail
    else:
        monkeypatch.setattr(_Worker, "start", fail)
    value.start_round()
    for _ in range(3):
        _APP.processEvents()
    assert value.worker is None and value._active_generation is None
    assert systems == ["无法开始这次对话，请检查模型设置。"]
    value.shutdown()


def test_preset_setup_failure_before_worker_dispatch_still_reports_one_pause(monkeypatch):
    from types import SimpleNamespace

    value, _, _, _, systems = _orchestrator(monkeypatch)
    pauses = []

    def fail(*_args):
        raise TimeoutError("private diagnostic")

    value.request_binding = SimpleNamespace(
        admission=SimpleNamespace(model_binding=object()),
        context_preparation=SimpleNamespace(prepare_client=fail),
        fail=lambda message, **options: pauses.append((message, options)),
    )
    value.start_round()
    assert not systems and not _Worker.instances
    assert pauses == [("网络连接中断，检查未完成。", {"reason": "network", "retry": True})]
    value.shutdown()


def test_cancel_discards_worker_callback_already_queued_to_gui(monkeypatch) -> None:
    value, conversation, parsed, chunks, systems = _orchestrator(monkeypatch)
    value._generation = 10
    value._active_generation = 10
    value._round_messages = [{"role": "user", "content": "hello"}]
    value._stage_c(10)
    worker = _Worker.instances[-1]
    late_finished = worker.on_finished
    late_chunk = worker.on_chunk
    late_error = worker.on_error

    def emit_late_callbacks() -> None:
        late_chunk("late chunk")
        late_error("late error")
        late_finished("late response")

    emitter = threading.Thread(target=emit_late_callbacks)
    emitter.start()
    emitter.join()
    value.cancel_current_round()
    _APP.processEvents()

    assert conversation.assistant_messages == []
    assert parsed == []
    assert chunks == []
    assert systems == []
    value.shutdown(wait=True, timeout=0.1)


def test_shutdown_waits_for_real_worker_and_late_callback_is_inert(monkeypatch) -> None:
    value, conversation, parsed, _, systems = _orchestrator(monkeypatch)
    value._generation = 3
    value._active_generation = 3
    value._round_messages = [{"role": "user", "content": "hello"}]
    value._stage_c(3)
    worker = _Worker.instances[-1]
    late_error = worker.on_error

    stopped = value.shutdown(wait=True, timeout=0.25)
    emitter = threading.Thread(target=lambda: late_error("late error"))
    emitter.start()
    emitter.join()
    _APP.processEvents()

    assert stopped is True
    assert worker.cancelled is True
    assert worker.join_timeout is not None
    assert conversation.assistant_messages == []
    assert parsed == []
    assert systems == []


def test_stale_generation_cannot_mutate_current_stream(monkeypatch) -> None:
    value, _, _, chunks, _ = _orchestrator(monkeypatch)
    value._generation = 1
    value._active_generation = 1
    value._round_messages = []
    value._stage_c(1)
    old_worker = _Worker.instances[-1]

    value.cancel_current_round()
    value._generation = 2
    value._active_generation = 2
    value._round_messages = []
    value._stage_c(2)
    new_worker = _Worker.instances[-1]
    value._streaming_generation = 2

    value._on_chunk(1, old_worker, "old")
    value._on_chunk(2, new_worker, "new")

    assert value._streaming_text == "new"
    assert chunks == []
    value.shutdown(wait=True, timeout=0.1)


def test_native_tool_turn_is_normalized_with_call_id(monkeypatch) -> None:
    value, conversation, parsed, _, _ = _orchestrator(monkeypatch)
    value._generation = 1
    value._active_generation = 1
    value._round_messages = []
    value._stage_c(1)
    worker = _Worker.instances[-1]

    value._on_finished(
        1,
        worker,
        LlmTurn(tool_calls=(LlmToolCall("call-1", "get_statistics", {}),), stop_reason="tool_calls"),
    )

    assert conversation.assistant_turns[0].tool_calls[0].id == "call-1"
    assert parsed[0]["steps"][0]["tool_call_id"] == "call-1"
    value.shutdown(wait=True, timeout=0.1)


def test_json_looking_text_is_never_executed(monkeypatch) -> None:
    value, _, parsed, _, _ = _orchestrator(monkeypatch)
    value._generation = 1
    value._active_generation = 1
    value._round_messages = []
    value._stage_c(1)
    worker = _Worker.instances[-1]

    value._on_finished(
        1,
        worker,
        LlmTurn(text='{"mode":"react","steps":[{"tool":"get_statistics","args":{}}]}'),
    )

    assert parsed[0]["steps"] == []
    value.shutdown(wait=True, timeout=0.1)


@pytest.mark.parametrize(
    "reason,expected,can_retry",
    [
        ("credentials", "密钥未通过验证", False),
        ("network", "网络连接中断", True),
        ("write_unknown", "查看操作记录", False),
        ("unknown", "未能完成这次回复", False),
    ],
)
def test_duplicate_worker_error_is_delivered_once_to_pause_owner(monkeypatch, reason, expected, can_retry):
    from types import SimpleNamespace

    value, _, _, _, systems = _orchestrator(monkeypatch)
    offers, failures = [], []
    value._on_retry_offer = offers.append
    value.request_binding = SimpleNamespace(fail=lambda message, **options: failures.append((message, options)))
    worker = value._worker = _Worker(None, [])
    worker.failure = reason
    value._generation = value._active_generation = 1
    for _ in range(2):
        value._on_error(1, worker, 'RuntimeError {"run_id":"private", "api_key":"secret", "detail":"401 network"}')
    assert not offers and not systems and len(failures) == 1
    text, options = failures[0]
    assert options["retry"] is can_retry and expected in text
    assert all(value not in text for value in ("RuntimeError", "private", "secret", "401", "{"))
    value.shutdown()


@pytest.mark.parametrize(
    "control,stage,args",
    [
        ("submit_request_routing", "routing", {"directives": []}),
        ("read_request_result", "execution", {"message_id": "m", "offset": 0, "limit": 100}),
    ],
)
def test_control_only_turn_is_handled_without_empty_response_warning(monkeypatch, control, stage, args):
    value, conversation, _, _, systems = _orchestrator(monkeypatch)
    handled, removed = [], []

    class Binding:
        def handle_response(self, parsed, turn):
            handled.append(parsed["control"])
            return True

    class Bubble:
        def set_text(self, text):
            pass

    binding = Binding()
    binding.stage = stage
    value.request_binding = binding
    value._generation = value._active_generation = 1
    worker = _Worker(None, [])
    value._worker = worker
    bubble = value._streaming_bubble = Bubble()
    value._on_remove_widget = removed.append
    turn = LlmTurn(tool_calls=(LlmToolCall("control-1", control, args),), stop_reason="tool_calls")
    value._on_finished(1, worker, turn)
    assert handled == [control]
    assert conversation.assistant_turns == [turn]
    assert removed == [bubble]
    assert systems == []


def test_genuinely_empty_response_still_warns(monkeypatch):
    value, _, _, _, systems = _orchestrator(monkeypatch)

    class Bubble:
        def set_text(self, text):
            pass

    value._generation = value._active_generation = 1
    worker = _Worker(None, [])
    value._worker = worker
    value._streaming_bubble = Bubble()
    value._on_finished(1, worker, LlmTurn())
    assert systems == ["模型未返回可显示内容，请重试。"]


@pytest.mark.parametrize("supports_properties", [True, False])
def test_finished_bubble_receives_canonical_message_identity_when_supported(monkeypatch, supports_properties):
    from transbridge.smart_assistant.conversation_manager import ConversationManager

    value, _, _, _, _ = _orchestrator(monkeypatch)
    conversation = value._conversation = ConversationManager()

    class Bubble:
        def set_text(self, text):
            self.text = text

    bubble = Bubble()
    properties = {}
    if supports_properties:
        bubble.setProperty = properties.__setitem__
    value._generation = value._active_generation = 1
    worker = value._worker = _Worker(None, [])
    value._streaming_bubble = bubble
    value._streaming_text = "answer"
    try:
        value._on_finished(1, worker, LlmTurn(text="answer"))
        identity = conversation.get_transcript()[-1]["message_id"]
        assert bubble.text == "answer"
        assert properties == ({"message_id": identity} if supports_properties else {})
        before = conversation.get_transcript()
        value._on_finished(1, worker, LlmTurn(text="stale completion"))
        assert conversation.get_transcript() == before
        assert properties == ({"message_id": identity} if supports_properties else {})
    finally:
        value.shutdown(wait=True, timeout=0.1)
