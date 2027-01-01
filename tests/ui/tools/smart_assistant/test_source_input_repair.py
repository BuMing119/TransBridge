from types import SimpleNamespace

from PyQt6.QtWidgets import QLabel, QPushButton, QWidget
import pytest

from tests.smart_assistant.tools.test_source_input_prerequisites import saved_context as saved_context_fixture
from transbridge.application.assistant_requests.models import RequestError
from transbridge.ui.coordinators.source_input_coordinator import SourceInputCoordinator
from transbridge.ui.tools.smart_assistant.source_input_binding import AssistantSourceInputBinding

saved_context = saved_context_fixture


def test_source_repair_keeps_the_action_and_shows_only_a_user_facing_reason(saved_context, monkeypatch):
    facade = QWidget()
    facade.context = saved_context
    facade.request_activity = SimpleNamespace(
        context="current",
        active=True,
        closed=False,
        admission=None,
        background=SimpleNamespace(
            submit=lambda _work, _received, *, failed: failed(
                RequestError("SOURCE_INPUT_REPAIR_BUSY", "private detail")
            )
        ),
    )
    chat = SimpleNamespace(controller=SimpleNamespace(handle_round_interrupted=lambda: None))
    cards = []
    binding = AssistantSourceInputBinding(facade, chat=chat, add_widget=cards.append)
    monkeypatch.setattr(
        "transbridge.ui.tools.smart_assistant.source_input_binding.ensure_execution", lambda *_args: True
    )
    intent = {"kind": "source_input", "request_id": "r", "project_id": "project", "variant_id": "variant"}
    try:
        binding.present({}, SimpleNamespace(success=False, data={"source_input_repair": intent}))
        button = cards[0].findChild(QPushButton)
        button.click()
        text = cards[0].findChild(QLabel).text()
        assert "稍后再补充输入" in text and button.isEnabled()
        assert "SOURCE_INPUT_REPAIR_BUSY" not in text and "private detail" not in text
    finally:
        facade.close()


def test_template_list_choice_reproposes_only_confirmed_ready_sources(saved_context, monkeypatch):
    facade = QWidget()
    facade.context = saved_context
    saved_context.slots["source-ready"] = SimpleNamespace(
        collection=saved_context.collection, source_snapshot=object(), label="Ready.esp"
    )
    opened, proposals = [], []
    saved_context.source_input_coordinator = SimpleNamespace(
        resolved_keys=lambda keys: tuple(keys),
        resolved_entry_keys=lambda keys: tuple(keys),
        entry_mappings=dict,
        ensure=lambda *args, **kwargs: opened.append((args, kwargs)),
    )
    monkeypatch.setattr(
        "transbridge.ui.tools.smart_assistant.source_input_binding.ensure_execution", lambda *_args: True
    )
    facade.request_activity = None
    action = AssistantSourceInputBinding(facade, chat=SimpleNamespace(), add_widget=lambda card: None)
    monkeypatch.setattr(action, "_repropose", lambda intent, step, *_args: proposals.append((intent, step)))
    intent = {
        "requirement": "template",
        "source_keys": ["source-ready", "source-saved"],
        "entry_keys": [entry.identity.to_dict() for entry in saved_context.collection],
        "project_id": "project",
        "variant_id": "variant",
    }
    original = {"tool": "write_back", "args": {"source_keys": list(intent["source_keys"]), "output_dir": "chosen"}}
    try:
        action._ensure(intent, original, None, QLabel(facade), QPushButton(facade), lambda exc: pytest.fail(str(exc)))
        assert opened[0][1]["allow_partial"] and not proposals
        assert "chosen" in opened[0][1]["operation_label"]
        opened[0][1]["on_scope_ready"](("source-ready",))
        assert len(proposals) == 1
        assert proposals[0][1]["args"]["source_keys"] == ["source-ready"]
        assert proposals[0][0]["_source_scope"] == {
            "requested_source_keys": ["source-ready", "source-saved"],
            "selected_source_keys": ["source-ready"],
            "resolved_source_keys": ["source-ready"],
        }
        assert original["args"]["source_keys"] == ["source-ready", "source-saved"]
        assert saved_context.slots["source-saved"].source_snapshot is None
    finally:
        facade.close()


def test_busy_repair_keeps_the_action_available_for_retry(saved_context):
    facade = QWidget()
    facade.context = saved_context
    source = SourceInputCoordinator(SimpleNamespace(context=saved_context))
    source._busy = True
    saved_context.source_input_coordinator = source
    facade.request_activity = None
    action = AssistantSourceInputBinding(facade, chat=SimpleNamespace(), add_widget=lambda card: None)
    label, button = QLabel(facade), QPushButton(facade)
    button.setEnabled(False)
    entry = saved_context.collection.get("unknown")
    action._ensure(
        {
            "entry_keys": [entry.identity.to_dict()],
            "requirement": "originals",
            "project_id": "project",
            "variant_id": "variant",
        },
        {"tool": "start_translation", "args": {}},
        None,
        label,
        button,
        lambda exc: pytest.fail(str(exc)),
    )
    assert button.isEnabled()
    facade.close()


def test_known_selected_targets_do_not_repair_an_unselected_unknown_sibling(saved_context, monkeypatch):
    facade = QWidget()
    facade.context = saved_context
    known = next(iter(saved_context.collection))
    saved_context.source_input_coordinator = SimpleNamespace(
        resolved_entry_keys=lambda keys: keys,
        entry_mappings=dict,
        ensure=lambda *_args, **_kwargs: pytest.fail("Unselected unknown original must not expand repair scope"),
    )
    facade.request_activity = None
    action = AssistantSourceInputBinding(facade, chat=SimpleNamespace(), add_widget=lambda card: None)
    prepared = []
    monkeypatch.setattr(action, "_repropose", lambda _intent, step, *_args: prepared.append(step))
    action._ensure(
        {"entry_keys": [known.identity.to_dict()], "requirement": "originals"},
        {"tool": "start_translation", "args": {}},
        None,
        QLabel(facade),
        QPushButton(facade),
        lambda exc: pytest.fail(str(exc)),
    )
    assert prepared[0]["args"]["entry_ids"] == [known.identity.serialize()]
    facade.close()
