"""Workbench configuration and scope parity without calling a provider."""

from types import SimpleNamespace

import httpx
from jsonschema import Draft202012Validator, ValidationError
import pytest

from tests.conftest import make_entry
from tests.contracts.config.test_unified_repository import _repository
from tests.ui.fixtures.current_editing import current_project_factory as project_fixture
from transbridge.application.mod_tasks.types import TaskError
from transbridge.config.llm import LLMConfig
from transbridge.config.paratranz_credentials import CredentialStorageError, SecretValue
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.desktop_actions.execution.translation_options import translation_config
from transbridge.desktop_actions.execution.translation_scope import translation_targets
from transbridge.desktop_actions.execution.types import ExecutionContext
from transbridge.desktop_actions.translation_config import ACTIONS, execute, prepare_start

current_project_factory = project_fixture


@pytest.fixture
def desktop(current_project_factory, monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    repo = _repository(tmp_path)
    repo.update_sections({
        "llm": {
            "provider": "anthropic",
            "model": "default",
            "base_url": "https://example.test",
            "workflow_codex_model": "local-model",
        }
    })
    load = LLMConfig.load_from_file
    environment = {"TRANSBRIDGE_LLM_API_KEY": "private-key"}

    def local_config():
        return load(repository=repo, environment=environment)

    monkeypatch.setattr(LLMConfig, "load_from_file", local_config)
    monkeypatch.setattr("transbridge.config.llm.get_data_dir", lambda: str(tmp_path))
    entries = [
        make_entry("line", "A", context="INFO:NAM1"),
        make_entry("name", "Name"),
        make_entry("line2", "B", "译文", 1, "DIAL:FULL|scene"),
        make_entry("locked", "C", "原译", 9, "INFO:NAM1"),
    ]
    app = current_project_factory(
        entries,
        labels={"line": ["check"], "name": ["check"]},
        label_library={"check": {"name": "Needs review", "color": "#999999"}},
    ).context
    app.config = SimpleNamespace(
        credential_configured=True, base_url="https://user:private-pass@example.test/private-path?token=private-remote"
    )
    return SimpleNamespace(
        app=app,
        keys=None,
        execution=lambda: ExecutionContext(app_context=app),
        ui=lambda operation: operation(app),
        commit=lambda operation: operation(),
        repository=repo,
        environment=environment,
    )


def _call(desktop, action, **params):
    name = f"translation.{action}"
    Draft202012Validator(ACTIONS[name].schema()).validate(params)
    return execute(desktop, name, params).data


def test_config_reports_effective_provider_and_updates_only_requested_preferences(desktop, tmp_path):
    settings = _call(desktop, "config")
    assert settings["provider"] == "anthropic" and settings["model"] == "default"
    assert settings["api_key_required"] and "private-" not in repr(settings)
    assert settings["paratranz"] == {"token_configured": True, "base_url_host": "example.test"}
    assert settings["saved_api"] == {
        "provider": "anthropic",
        "model": "default",
        "base_url_host": "example.test",
        "api_key_configured": True,
    }
    assert _call(desktop, "set_config", temperature=0.4)["changed_fields"] == ["temperature"]
    _call(desktop, "set_config", model="api-model")
    order = ["csv", "json", "dynamic", "paratranz", "excel"]
    path = str(tmp_path / "glossary.csv")
    _call(desktop, "set_terms", term_sources=order, csv_path=path)
    saved = _call(desktop, "config")
    assert saved["config_revision"] == settings["config_revision"] + 3
    assert saved["temperature"] == 0.4 and saved["local_csv_path"] == path and saved["term_priority"] == order
    assert saved["provider"] == "anthropic" and saved["model"] == "api-model"
    api = desktop.repository.load()
    assert api.value("llm", "model") == "api-model"
    assert api.value("llm", "provider") == "anthropic" and api.value("llm", "base_url") == "https://example.test"
    assert "private-" not in repr(saved)


def test_agent_argument_is_one_shot_and_cannot_configure_the_runtime(desktop):
    before = _call(desktop, "config")
    assert _call(desktop, "preview", agent="codex") == _call(desktop, "preview")
    with pytest.raises(ValidationError):
        _call(desktop, "set_config", agent="codex")
    for params in ({"agent": None}, {"agent": "unknown"}, {"agent": "codex", "model": "forced"}):
        with pytest.raises(ValidationError):
            _call(desktop, "preview", **params)
    assert _call(desktop, "config") == before
    assert translation_config("translate", {}).provider == before["provider"]


def test_invalid_or_retired_config_request_never_persists(desktop):
    before = desktop.repository.load()
    change = {"provider": "anthropic", "base_url": "https://untrusted.test", "model": "m"}
    with pytest.raises(ValidationError):
        _call(desktop, "set_config", **change, api_key="private-replacement")
    with pytest.raises(TaskError, match="确认"):
        execute(desktop, "translation.set_config", change)
    with pytest.raises(TaskError):
        _call(desktop, "set_terms", csv_path="../untrusted.csv")

    def revoked(operation):
        raise TaskError("CANCELLED", "revoked")

    desktop.commit = revoked
    with pytest.raises(TaskError, match="revoked"):
        _call(desktop, "set_config", temperature=0.5)
    assert desktop.repository.load() == before


_API = {"provider": "openai_compatible", "base_url": "https://service.test/v1", "model": "api-model"}


@pytest.mark.parametrize("stored", [True, False])
def test_endpoint_change_requires_consent_for_current_key_and_revision(desktop, monkeypatch, stored):
    from PyQt6.QtWidgets import QApplication

    from transbridge.ui.settings.ai_service_page import AiServicePage
    from transbridge.ui.settings.draft import SettingsConfigDraft

    monkeypatch.setattr(httpx.Client, "send", lambda *a, **k: pytest.fail("unexpected network request"))
    if stored:
        desktop.environment.clear()
        desktop.repository.credential_store.set(LLMConfig().credential_ref, SecretValue("private-key"))
    before = desktop.repository.load()
    revision = _call(desktop, "config")["config_revision"]
    approval = dict(confirmed=True, config_revision=revision, reuse_api_key=True)
    for missing in approval:
        incomplete = {key: value for key, value in approval.items() if key != missing}
        with pytest.raises(TaskError) as error:
            _call(desktop, "set_config", **_API, **incomplete)
        assert error.value.code == "CONFIRMATION_REQUIRED"
    with pytest.raises(TaskError) as error:
        _call(desktop, "set_config", **_API, **dict(approval, config_revision=revision - 1))
    assert error.value.code == "config_revision_conflict"
    assert desktop.repository.load() == before

    result = _call(desktop, "set_config", **_API, **approval, temperature=0.15)
    assert set(result["changed_fields"]) == {*_API, "temperature"}
    assert result["config_revision"] == revision + 1
    saved = _call(desktop, "config")
    assert saved["provider"] == _API["provider"] and saved["model"] == _API["model"]
    assert saved["saved_api"] == {
        "provider": "openai_compatible",
        "base_url_host": "service.test",
        "model": "api-model",
        "api_key_configured": True,
    }
    assert "private-" not in repr((result, saved, desktop.repository.load()))
    assert translation_config("translate", {"agent": "codex"}).provider == "codex"
    assert desktop.repository.load().value("llm", "workflow_codex_model") is None
    app = QApplication.instance() or QApplication([])
    assert app
    draft = SettingsConfigDraft(LLMConfig.load_from_file())
    page = AiServicePage(draft.llm)
    assert page.provider_combo.currentData() == _API["provider"]
    assert page.base_url_edit.text() == _API["base_url"] and page.model_edit.text() == _API["model"]
    page.close()
    config = translation_config("translate", {})
    assert all(getattr(config, field) == value for field, value in _API.items())
    assert config.api_key == "private-key" and config.temperature == 0.15


@pytest.mark.parametrize(
    "url",
    [
        "http://service.test/v1",
        "http://localhost.example.test/v1",
        "https://private-account:private-key@service.test",
        "https://service.test/v1?token=private-input",
        "https://service.test/private-key",
        "https://service.test/private%2Dkey",
        "https://service.test/#private-fragment",
        "https://[private-address",
        "https://service.test:private-port",
    ],
)
def test_unsafe_endpoints_never_persist_or_echo_inputs(desktop, url):
    before = desktop.repository.load()
    with pytest.raises(TaskError) as error:
        _call(
            desktop,
            "set_config",
            **dict(_API, base_url=url),
            confirmed=True,
            config_revision=before.revision,
            reuse_api_key=True,
        )
    assert "private-" not in str(error.value)
    assert desktop.repository.load() == before


@pytest.mark.parametrize(
    "model",
    ["https://private-host.test/model", "/private-account/model", r"C:\private-folder\model", "prefix-private-key"],
)
def test_unsafe_model_names_never_persist_or_echo_inputs(desktop, model):
    before = desktop.repository.load()
    with pytest.raises(TaskError) as error:
        _call(desktop, "set_config", model=model)
    assert "private-" not in str(error.value)
    assert desktop.repository.load() == before


def test_replacement_checks_atomic_group_and_binds_anthropic_default(desktop, monkeypatch):
    desktop.environment.clear()
    assert _call(desktop, "config")["saved_api"]["api_key_configured"] is False
    for missing in _API:
        with pytest.raises(TaskError) as error:
            _call(desktop, "set_config", confirmed=True, **{k: v for k, v in _API.items() if k != missing})
        assert error.value.code == "config_endpoint_group_incomplete"
    _call(desktop, "set_config", confirmed=True, **dict(_API, base_url="http://127.0.0.1:8080/v1"))
    assert _call(desktop, "config")["saved_api"]["base_url_host"] == "127.0.0.1"
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://unapproved.test")
    _call(desktop, "set_config", confirmed=True, provider="anthropic", base_url="", model="claude")
    assert LLMConfig.load_from_file().base_url == "https://api.anthropic.com"


def test_unreadable_store_is_not_an_empty_credential(desktop, monkeypatch):
    def failed(reference):
        raise CredentialStorageError("private-storage-error")

    desktop.environment.clear()
    monkeypatch.setattr(desktop.repository.credential_store, "get", failed)
    snapshot = desktop.repository.load()
    saved = _call(desktop, "config")
    assert saved["saved_api"]["api_key_configured"] is None
    with pytest.raises(TaskError) as error:
        _call(desktop, "set_config", confirmed=True, **_API, config_revision=snapshot.revision, reuse_api_key=True)
    assert error.value.code == "CREDENTIAL_UNAVAILABLE"
    assert "private-" not in repr((saved, error.value))
    assert desktop.repository.load() == snapshot


def test_anthropic_environment_token_also_requires_explicit_approval_even_without_api_key(desktop, monkeypatch):
    desktop.environment.clear()
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "private-bearer")
    saved = _call(desktop, "config")
    assert saved["saved_api"]["api_key_configured"] is False
    change = dict(_API, provider="anthropic", confirmed=True, config_revision=saved["config_revision"])
    with pytest.raises(TaskError, match="Anthropic 环境凭据") as error:
        _call(desktop, "set_config", **change)
    assert error.value.code == "CONFIRMATION_REQUIRED"
    with pytest.raises(TaskError):
        _call(desktop, "set_config", **dict(change, base_url="https://service.test/private-bearer"), reuse_api_key=True)
    result = _call(desktop, "set_config", **change, reuse_api_key=True)
    assert result["config_revision"] == saved["config_revision"] + 1
    assert "private-bearer" not in repr((saved, error.value, result, desktop.repository.load()))


def test_same_endpoint_keeps_credentials_and_legacy_urls_only_expose_hostname(desktop):
    _call(desktop, "set_config", confirmed=True, provider="anthropic", base_url="https://example.test", model="new")
    assert LLMConfig.load_from_file().model == "new"
    desktop.repository.update_sections({
        "llm": dict(
            _API,
            base_url="https://user:private-pass@legacy.test/private-path?token=private-input",
            workflow_codex_model="",
        )
    })
    saved = _call(desktop, "config")
    assert saved["base_url_host"] == saved["saved_api"]["base_url_host"] == "legacy.test"
    assert "private-" not in repr(saved)


def test_conflicting_commit_or_provider_only_change_never_reroutes_existing_key(desktop):
    before = desktop.repository.load()
    with pytest.raises(TaskError, match="reuse_api_key"):
        _call(desktop, "set_config", confirmed=True, **dict(_API, base_url="https://example.test"))

    def concurrent_edit(operation):
        desktop.repository.update_sections({"llm": {"temperature": "0.7"}})
        return operation()

    desktop.commit = concurrent_edit
    with pytest.raises(TaskError) as error:
        _call(desktop, "set_config", confirmed=True, **_API, config_revision=before.revision, reuse_api_key=True)
    assert error.value.code == "config_revision_conflict"
    after = desktop.repository.load()
    assert after.value("llm", "temperature") == "0.7"
    assert all(after.value("llm", key) == before.value("llm", key) for key in _API)


def test_saved_scope_and_one_shot_filters_distinguish_dialogue_translation_and_strict_review(desktop):
    saved = _call(desktop, "set_scope", stages=[0], categories=["对话"], labels=["Needs review"])
    assert saved["labels"] == ["check"] and desktop.app.translation_scope == saved
    assert _call(desktop, "preview") == {"matched": 1, "total": 4, "scope": saved}
    assert _call(desktop, "preview", scope="source")["matched"] == 2
    assert _call(desktop, "preview", mode="mixed", categories=["对话"])["matched"] == 2
    options = dict(agent="codex", mode="polish", strategy="strict", intensity="heavy", categories=["对话"])
    assert _call(desktop, "preview", **options)["matched"] == 1
    ctx = desktop.execution()
    args, rows = prepare_start(desktop, options, ctx)
    assert [entry.key for entry in translation_targets(args, ctx, rows, mode=args["mode"])] == ["line2"]
    config = translation_config(args["mode"], args)
    assert (config.pp_strategy, config.pp_polish_level, config.provider) == ("strict", "aggressive", "codex")
    assert not config.model and not config.api_key and not config.base_url
    assert translation_config("translate", {}).provider == "anthropic"
    assert desktop.app.translation_scope == saved
    with pytest.raises(TaskError):
        _call(desktop, "preview", strategy="strict")
    with pytest.raises(TaskError):
        _call(desktop, "set_scope", labels=["missing"])
    assert desktop.app.translation_scope == saved


@pytest.mark.parametrize("scope", ["selection", "filtered", "launch"])
def test_frozen_targets_intersect_filters_and_never_expand_a_missing_or_empty_selection(desktop, scope):
    desktop.keys = ()
    assert _call(desktop, "preview", scope=scope)["matched"] == 0
    line = desktop.app.collection.get("line")
    desktop.keys = (line.identity,)
    assert _call(desktop, "preview", scope=scope, categories=["人名"])["matched"] == 0
    assert _call(desktop, "preview", scope=scope, categories=["对话"])["matched"] == 1
    desktop.keys = (line.identity, make_entry("deleted").identity)
    with pytest.raises(TaskError, match="部分选定词条"):
        _call(desktop, "preview", scope=scope)


def test_preview_recounts_after_same_source_label_change(desktop, monkeypatch):
    from transbridge.desktop_actions.execution.translation_settings import TranslationSettings

    preview = TranslationSettings.get_scope_preview

    def update_labels(settings, *args, **kwargs):
        result = preview(settings, *args, **kwargs)
        if result.data["matched"]:
            assert desktop.app.replace_projected_labels({}, desktop.app.label_library).is_success
        return result

    monkeypatch.setattr(TranslationSettings, "get_scope_preview", update_labels)
    assert _call(desktop, "preview", labels=["Needs review"])["matched"] == 0


def test_preview_does_not_keep_retrying_while_the_source_is_changing(desktop, monkeypatch):
    from transbridge.desktop_actions.execution.translation_settings import TranslationSettings
    from transbridge.persistence.project_store.format import ProjectStorageConflict

    def conflict(*_args, **_kwargs):
        raise ProjectStorageConflict("outdated token")

    monkeypatch.setattr(TranslationSettings, "get_scope_preview", conflict)
    with pytest.raises(TaskError) as error:
        _call(desktop, "preview")
    assert error.value.code == "READ_STALE"
    assert isinstance(error.value.__cause__, ProjectStorageConflict)


def test_full_key_selects_one_of_two_rows_with_the_same_id_and_key(desktop, current_project_factory):
    entries = [
        TranslationEntry("same", "same", original, "", 0, "INFO:NAM1", requires_original_match=True)
        for original in ("first", "second")
    ]
    app = current_project_factory(entries).context
    desktop.ui = lambda operation: operation(app)
    desktop.keys = (entries[1].identity,)
    ctx = ExecutionContext(app_context=app)
    args, rows = prepare_start(desktop, {"refs": ["row"]}, ctx)
    assert [entry.original for entry in translation_targets(args, ctx, rows, mode="translate")] == ["second"]
