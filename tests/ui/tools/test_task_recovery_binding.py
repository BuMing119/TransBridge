from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.entry_mutations import update_entry
from tests.ui.tools.test_ai_task_session import _Context
from transbridge.application.translation.task_config_snapshot import execution_signature as signature
from transbridge.application.translation.task_entry_results import TaskEntryResults
from transbridge.application.translation.task_scope import SourceTask
from transbridge.config.llm import LLMConfig
from transbridge.ui.tools.ai_translator.task_recovery_binding import (
    TaskRecoveryBinding,
    complete_empty_recovery,
    recovery_sources,
)


def setup_binding(tmp_path):
    ctx = _Context()
    tasks = tuple(
        SourceTask(key, slot.label, None, slot.collection, (), tuple(slot.collection))
        for key, slot in ctx.slots.items()
    )
    request = SimpleNamespace(
        run_id="run",
        recovery_task_id=None,
        config=LLMConfig(model="test"),
        spec=SimpleNamespace(mode="polish", execution_profile=SimpleNamespace(enable_proofread=True)),
    )
    session = SimpleNamespace(
        project_dir=tmp_path,
        version_identity=ctx.active_version_identity,
        tasks=tasks,
        completed=False,
        project_saved=False,
    )
    binding = TaskRecoveryBinding(request, session)
    window = SimpleNamespace(
        _ctx=ctx, _view_port=SimpleNamespace(mode="polish"), _recovery_selection=(binding.record, False)
    )
    return binding, request, session, window


@pytest.mark.parametrize(
    "field,value,changed",
    [
        ("max_output_tokens", 200, True),
        ("max_tokens_per_batch", 4000, True),
        ("model", "other", True),
        ("target_lang", "en", True),
        ("api_key", "credential", False),
        ("max_concurrent", 10, False),
        ("llm_max_retries", 8, False),
        ("mcp_auth_token", "token", False),
    ],
)
def test_signature(field, value, changed):
    original = LLMConfig(model="test", max_output_tokens=100)
    updated = deepcopy(original)
    setattr(updated, field, value)
    assert (signature(original) != signature(updated)) == changed


def test_legacy_task_fields_preserve_signature_without_changing_active_settings(tmp_path):
    from transbridge.application.translation.task_config_snapshot import execution_snapshot, restore_execution_snapshot

    binding, request, _, window = setup_binding(tmp_path)
    snapshot = execution_snapshot(request.config)
    assert not any(key.startswith("guardrails_") for key in snapshot)
    snapshot.update(
        guardrails_enable_admin_confirm=True,
        guardrails_enable_input_validation=False,
        guardrails_enable_output_validation=True,
        guardrails_max_input_size=2048,
        guardrails_write_require_confirm=False,
    )
    binding.record["config_digest"] = signature(snapshot)
    restored = restore_execution_snapshot(request.config, snapshot).copy_for_execution()
    assert not hasattr(restored, "guardrails_max_input_size")
    assert execution_snapshot(restored) == snapshot
    assert recovery_sources(window, restored)
    restored.model = "different"
    with pytest.raises(ValueError):
        recovery_sources(window, restored)


@pytest.mark.parametrize("name", ["guardrails_max_input_size", "guardrails_unknown", "guardrails_enable_admin_confirm"])
def test_legacy_task_rejects_malformed_and_unknown_fields(name):
    from transbridge.application.translation.task_config_snapshot import restore_execution_snapshot

    with pytest.raises(ValueError):
        restore_execution_snapshot(LLMConfig(), {name: "malformed"})


def test_exact_identities_and_object_ownership(tmp_path):
    _, request, _, window = setup_binding(tmp_path)
    tasks = recovery_sources(window, request.config)
    assert [task.entries[0].identity.namespace.value for task in tasks] == ["first", "second", "third"]
    assert all(task.entries[0] is next(iter(task.collection)) for task in tasks)


@pytest.mark.parametrize("change", ["project", "duplicate", "mode"])
def test_invalid_scope(tmp_path, change):
    _, request, _, window = setup_binding(tmp_path)
    record = window._recovery_selection[0]
    if change == "project":
        window._ctx.active_version_identity = ("other", "variant")
    elif change == "duplicate":
        record["sources"].append(deepcopy(record["sources"][0]))
    else:
        window._view_port.mode = "mixed"
    with pytest.raises(ValueError):
        recovery_sources(window, request.config)


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("change", ["source", "key", "hidden", "locked", "empty"])
def test_unavailable_entries_do_not_block_remaining_scope(tmp_path, restart, change):
    from transbridge.converter.translation_entry_collection import TranslationEntryCollection

    binding, request, _, window = setup_binding(tmp_path)
    binding.record.pop("recovery_contract")  # Historical proofreading used permissive scope filtering.
    window._recovery_selection = (binding.record, restart)
    if change == "source":
        del window._ctx.slots["first"]
    elif change == "key":
        window._ctx.slots["first"].collection = TranslationEntryCollection([])
    elif change == "empty":
        update_entry(window._ctx.collection, next(iter(window._ctx.collection)), original=" ")
    else:
        update_entry(window._ctx.collection, next(iter(window._ctx.collection)), stage=-1 if change == "hidden" else 9)
    tasks = recovery_sources(window, request.config)
    assert [task.key for task in tasks if task.entries] == ["second", "third"]


def test_changed_original_cannot_be_mistaken_for_already_applied_result(tmp_path):
    binding, request, _, window = setup_binding(tmp_path)
    entry = next(iter(window._ctx.slots["second"].collection))
    binding.record["applied_entries"] = [
        {
            "entry_key": entry.identity.to_dict(),
            "original": entry.original,
            "text": entry.translation,
            "stage": entry.stage,
        }
    ]
    entry = update_entry(window._ctx.slots["second"].collection, entry, original="Changed source")
    restored = recovery_sources(window, request.config)
    assert restored[1].entries[0].original == "source"
    assert window._ctx.slots["second"].collection.get(entry.identity).original == "Changed source"


def test_empty_recovery_completes_without_claiming_project_was_saved(tmp_path):
    binding, request, _, window = setup_binding(tmp_path)
    binding.release()
    binding.record.pop("recovery_contract")
    for slot in window._ctx.slots.values():
        update_entry(slot.collection, next(iter(slot.collection)), stage=9)
    window._task_project_directory_provider = lambda: tmp_path
    window._task_recovery_registry = SimpleNamespace(history_windows=[Mock()], changed=Mock())
    window.close = Mock()
    tasks = recovery_sources(window, request.config)
    assert complete_empty_recovery(window, tasks)
    record = binding.store.load(binding.record["task_id"])
    assert record["state"] == "completed" and "project_saved" not in record
    window.close.assert_called_once_with()
    window._task_recovery_registry.history_windows[0].refresh.assert_called_once_with()


def test_empty_recovery_cannot_mark_a_damaged_manifest_completed(tmp_path):
    binding, _, _, window = setup_binding(tmp_path)
    window._task_project_directory_provider = lambda: tmp_path
    window.close = Mock()
    path = binding.store._path(binding.record["task_id"])
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="Cannot read task recovery"):
        complete_empty_recovery(window, ())
    assert path.read_text(encoding="utf-8") == "{"
    window.close.assert_not_called()


def test_restart_with_no_remaining_entries_defers_selection_until_start(tmp_path, monkeypatch):
    from transbridge.ui.tools.ai_translator import task_recovery_binding

    binding, request, _, window = setup_binding(tmp_path)
    window._ctx.slots.clear()
    window._recovery_selection = (binding.record, True)
    window._task_project_directory_provider = lambda: tmp_path
    window._config_presenter = SimpleNamespace(build=lambda: request.config)
    window.close = Mock()
    show = Mock()
    monkeypatch.setattr(task_recovery_binding, "configure_recovery", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("transbridge.ui.windowing.show_and_activate", show)
    task_recovery_binding.open_recovery(window, binding.record, restart=True)
    assert binding.store.load(binding.record["task_id"])["state"] != "completed"
    show.assert_called_once_with(window)
    window.close.assert_not_called()


def test_changed_config_requires_restart(tmp_path):
    _, request, _, window = setup_binding(tmp_path)
    request.config.model = "new"
    with pytest.raises(ValueError, match="重新开始"):
        recovery_sources(window, request.config)
    window._recovery_selection = (window._recovery_selection[0], True)
    assert len(recovery_sources(window, request.config)) == 3


def test_skip_requires_exact_saved_result(tmp_path):
    binding, request, _, window = setup_binding(tmp_path)
    entry = next(iter(window._ctx.slots["second"].collection))
    binding.record["applied_entries"] = [
        {
            "entry_key": entry.identity.to_dict(),
            "original": entry.original,
            "text": entry.translation,
            "stage": entry.stage,
        }
    ]
    assert not recovery_sources(window, request.config)[1].entries
    binding.record["applied_entries"][0]["text"] = "未保存"
    assert recovery_sources(window, request.config)[1].entries


def test_continuation_does_not_overwrite_manifest(tmp_path):
    binding, request, session, _ = setup_binding(tmp_path)
    request.recovery_task_id = binding.record["task_id"]
    binding.release()
    session.tasks = session.tasks[1:]
    resumed = TaskRecoveryBinding(request, session)
    assert len(resumed.record["sources"]) == 3
    resumed.release()
    request.config.model = "changed"
    with pytest.raises(ValueError, match="不匹配"):
        TaskRecoveryBinding(request, session)


def test_lifecycle_records_saved_evidence_only(tmp_path):
    binding, _, session, window = setup_binding(tmp_path)
    entry = next(iter(window._ctx.collection))
    results = TaskEntryResults(session.tasks, "run")
    results.entries[entry.identity] = replace(
        results.entries[entry.identity], status="succeeded", applied=True, text="候选", stage=1
    )
    run = SimpleNamespace(state="completed", user_cancelled=False, shutting_down=False, entries=results)
    session.completed = True
    binding.update(run)
    assert binding.record["state"] == "completed" and not binding.record["applied_entries"]
    assert binding.record["applied"] and not binding.record["project_saved"]
    run.shutting_down = True
    binding.update(run)
    assert binding.record["state"] == "completed" and not binding.record["applied_entries"]
    run.shutting_down = False
    session.project_saved = True
    binding.update(run)
    assert binding.record["state"] == "completed" and binding.record["applied_entries"]
    assert binding.record["applied"] and binding.record["project_saved"]
    run.user_cancelled = run.shutting_down = True
    binding.update(run)
    assert binding.record["state"] == "cancelled"


def test_translation_has_complete_recovery_manifest(tmp_path):
    _, request, session, _ = setup_binding(tmp_path)
    request.run_id = "translation"
    task = session.tasks[0]
    session.tasks = (replace(task, translate_entries=task.polish_entries, polish_entries=()),)
    binding = TaskRecoveryBinding(request, session)
    assert binding.supported and binding.record["recovery_contract"] == 2
    source = binding.record["sources"][0]
    assert source["translate_keys"] and not source["polish_keys"]
    assert source["inputs"][0]["original"] == task.polish_entries[0].original
    assert binding.record["execution_runs"] == ["translation"]


def test_update_does_not_swallow_storage_errors(tmp_path, monkeypatch):
    binding, request, session, _ = setup_binding(tmp_path)

    def failed(*args, **kwargs):
        raise OSError("磁盘写入失败")

    monkeypatch.setattr(binding.store, "mutate_metadata", failed)
    run = SimpleNamespace(
        state="running",
        user_cancelled=False,
        shutting_down=False,
        entries=TaskEntryResults(session.tasks, request.run_id),
    )
    with pytest.raises(OSError, match="磁盘写入失败"):
        binding.update(run)
    run.state = "unrecognized"
    with pytest.raises(ValueError, match="未知任务状态"):
        binding.update(run)


_application = None


def test_continue_agent_task_uses_normal_continue_action(monkeypatch):
    from PyQt6.QtWidgets import QMessageBox

    from transbridge.ui.tools.ai_translator import task_recovery_binding as binding

    actions = []
    window = SimpleNamespace(on_start=lambda: actions.append("start"), close=lambda: actions.append("close"))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: pytest.fail("unexpected confirmation"))
    monkeypatch.setattr(binding, "configure_recovery", lambda *a, **k: actions.append("configure"))
    binding.open_recovery(window, {"execution_config": {"provider": "codex"}})
    assert actions == ["configure", "start"]


def test_configure_recovery_locks_scope_and_displays_original_task(tmp_path):
    from PyQt6.QtWidgets import QApplication, QCheckBox, QPushButton, QRadioButton, QVBoxLayout, QWidget

    from transbridge.ui.tools.ai_translator.task_recovery_binding import configure_recovery
    from transbridge.ui.tools.ai_translator.task_sources_view import TaskSourcesView

    global _application
    _application = QApplication.instance() or QApplication([])
    binding, request, _, fake = setup_binding(tmp_path)
    window = QWidget()
    window._config_presenter = SimpleNamespace(restore_task_config=lambda *_: request.config)
    QVBoxLayout(window)
    controls = SimpleNamespace(
        **{f"mode_{name}": QRadioButton(window) for name in ("translate", "polish", "mixed", "custom")},
        scope_stack=QWidget(window),
        start_btn=QPushButton(window),
    )
    window._view = SimpleNamespace(
        controls=controls,
        sources_panel=TaskSourcesView(fake._ctx, window),
        _scope_filter_box=QWidget(window),
        resume_proofread=QCheckBox(window),
    )
    configure_recovery(window, binding.record)
    assert controls.mode_polish.isChecked()
    assert not controls.mode_polish.isEnabled() and not window._view.sources_panel.isEnabled()
    assert not window._view._scope_filter_box.isEnabled() and not controls.scope_stack.isEnabled()
    assert controls.start_btn.text() == "继续任务"
    assert binding.record["created_at"] in window._view.recovery_notice.text()
    assert "原范围 3 条" in window._view.recovery_notice.text()
    configure_recovery(window, binding.record, restart=True)
    assert controls.start_btn.text() == "重新开始"
    window.close()


def test_temporary_configuration_restores_with_current_secrets_without_global_write(monkeypatch):
    import json

    from tests.ui.tools.test_unified_task_config import View
    from transbridge.application.translation.task_config_snapshot import execution_snapshot
    from transbridge.ui.tools.ai_translator.config_presenter import ConfigPresenter

    global_config = LLMConfig(model="global", api_key="old-secret")
    global_config.embedding.api_key = "old-embedding-secret"
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda: global_config)
    writes = []
    monkeypatch.setattr(LLMConfig, "save_to_file", lambda self: writes.append(self))
    first_view = View()
    first = ConfigPresenter(first_view, task_draft=True)
    first.load()
    first.switch_preset("polish")
    first_view.config.model = "temporary-model"
    first_view.config.max_output_tokens = 700
    first_view.config.max_tokens_per_batch = 1700
    first_view.config.max_concurrent = 7
    frozen = first.build()
    snapshot = execution_snapshot(frozen)
    assert "old-secret" not in json.dumps(snapshot)
    assert "old-embedding-secret" not in json.dumps(snapshot)
    global_config.api_key = "current-secret"
    global_config.embedding.api_key = "current-embedding-secret"
    second_view = View()
    second = ConfigPresenter(second_view, task_draft=True)
    second.load()
    second.switch_preset("polish")
    second.restore_task_config(snapshot, "polish")
    restored = second.build()
    assert signature(restored) == signature(frozen)
    assert restored.workflow_profiles == frozen.workflow_profiles
    assert restored.max_output_tokens == 700 and restored.max_tokens_per_batch == 1700
    assert restored.max_concurrent == 7
    assert restored.api_key == "current-secret"
    assert restored.embedding.api_key == "current-embedding-secret"
    assert global_config.model == "global" and not writes


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("use_codex", [False, True])
def test_real_window_recovery_hydration_and_deferred_refresh(tmp_path, monkeypatch, restart, use_codex):
    from PyQt6.QtWidgets import QApplication

    from transbridge.application.translation.ai_execution_profile import AiExecutionProfile
    from transbridge.ui.tools.ai_translator.ai_translator_window import AITranslatorWindow
    from transbridge.ui.tools.ai_translator.task_recovery_binding import configure_recovery

    global _application
    _application = QApplication.instance() or QApplication([])
    global_config = LLMConfig(model="global-model", api_key="current-key")
    monkeypatch.setattr(LLMConfig, "load_from_file", lambda: global_config)
    writes = []
    monkeypatch.setattr(LLMConfig, "save_to_file", lambda self: writes.append(self))
    original_context = _Context()
    slot = original_context.slots["second"]
    context = SimpleNamespace(
        slots={"second": slot},
        active_slot=slot,
        collection=slot.collection,
        active_version_identity=("project", "variant"),
        esp_path=None,
        current_project=None,
        entry_labels={},
        label_library={},
    )
    workbench = SimpleNamespace(filtered_entries=lambda: tuple(slot.collection), locate_entry=lambda _: None)
    original = AITranslatorWindow(context, workbench)
    reopened = None
    try:
        original._view.controls.mode_polish.setChecked(True)
        original._view.controls.model_edit.setText("temporary-model")
        original._view.controls.tokens_spin.setValue(1700)
        original._view.controls.output_tokens_spin.setValue(700)
        _application.processEvents()
        from transbridge.config.llm import workflow_config

        config = workflow_config(original._config_presenter.build(), agent="codex" if use_codex else None)
        task = SourceTask("second", slot.label, None, slot.collection, (), tuple(slot.collection))
        request = SimpleNamespace(
            run_id="real-window",
            recovery_task_id=None,
            config=config,
            spec=SimpleNamespace(mode="polish", execution_profile=AiExecutionProfile.from_config("polish", config)),
        )
        session = SimpleNamespace(project_dir=tmp_path, version_identity=("project", "variant"), tasks=(task,))
        record = TaskRecoveryBinding(request, session).record
        original.close()
        reopened = AITranslatorWindow(context, workbench)
        configure_recovery(reopened, record, restart=restart)
        reopened.request_task_refresh()
        _application.processEvents()
        reopened.update_estimate()
        _application.processEvents()
        actual = reopened._config_presenter.build()
        if restart:
            assert actual.model == "global-model"
        else:
            assert signature(actual) == record["config_digest"]
            assert actual.model == ("" if use_codex else "temporary-model")
            assert actual.max_output_tokens == 700 and actual.max_tokens_per_batch == 1700
        if not restart and use_codex:
            assert actual.provider == "codex" and not actual.api_key
        else:
            assert actual.api_key == "current-key"
        assert reopened._view.controls.start_btn.text() == ("重新开始" if restart else "继续任务")
        assert reopened._view.controls.start_btn.isEnabled(), reopened._view.controls.preflight_label.full_text
        assert len(recovery_sources(reopened, actual)[0].entries) == 1
        assert not writes
    finally:
        original.close()
        if reopened is not None:
            reopened.close()
        _application.processEvents()
