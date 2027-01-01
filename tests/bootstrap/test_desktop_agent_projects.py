# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Desktop resource capture and selection authorization against real persisted assistant requests."""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.application.assistant_requests.test_request_repository import _proposal
from tests.bootstrap.test_assistant_agent_projects import _completion, _project, _respond
from tests.conftest import make_entry
from tests.persistence.project_store.test_record_field_reads import project as paged_project
from tests.routing_fixtures import apply_routing_fixture
from tests.smart_assistant.agents.test_agent_loop import Script
from transbridge.application.assistant_agents.capabilities import QUERY_NAMES
from transbridge.application.contracts import RequestContext
from transbridge.application.translation.entry_alias import ai_entry_key
from transbridge.bootstrap.composition import build_runtime
from transbridge.config.llm import LLMConfig
from transbridge.persistence.project_store.connection import project_connection
from transbridge.smart_assistant.agents.desktop import desktop_agent_resources, update_desktop_agents
from transbridge.smart_assistant.desktop_agent_projects import capture_desktop_project, prepare_desktop_project


@pytest.fixture
def desktop(tmp_path):
    options = desktop_agent_resources(client_factory=lambda _config: Script(_respond))
    runtime = build_runtime(
        settings={
            "persistence_v2_root": tmp_path / "v2",
            "ui_config_path": tmp_path / "prefs.json",
            "translation_memory_root": tmp_path / "memory",
        },
        use_cases={"assistant_agent_resources": options},
    )
    try:
        service = runtime.use_cases.resolve("gui_session_commands").assistant_requests
        config = LLMConfig(model="test", api_key="test-key", assistant_context_window=16384)
        assert update_desktop_agents(service.agent_runtime, config)
        yield runtime, service, service.agent_runtime
    finally:
        runtime.close()


def _with_terms(project):
    snapshot = project.terminology.snapshot()
    calls = []

    def effective(project_id, variant_id):
        assert (project_id, variant_id) == project.workbench.active_version_identity
        calls.append((project_id, variant_id))
        return SimpleNamespace(effective_snapshot=lambda _ctx: snapshot)

    project.workbench.effective_terminology_factory = effective
    return calls


def test_original_selection_is_bound_once_with_the_correct_terms_and_no_implicit_regrant(desktop):
    runtime, service, agents = desktop
    first = _project(runtime, 1, "正")
    second = _project(runtime, 2, "反")
    calls = _with_terms(first)
    _with_terms(second)
    original = first.request(service)
    first.workbench.collection.add(make_entry("hidden", "Outside selection"))
    first.workbench.selected_entries = tuple(first.workbench.collection)
    captured = capture_desktop_project(first.workbench)
    assert not calls and not agents.projects.has_binding(first.context, original)
    assert prepare_desktop_project(agents, first.context, original, captured)
    assert agents.projects.has_binding(first.context, original)
    assert not agents.projects.has_binding(second.context, original)
    scope = agents.scope_for(first.context, original)
    assert len(scope.keys) == 1
    assert scope.read(scope.keys)[0].translation == "正"
    assert agents.grants_for(first.context, original) == QUERY_NAMES
    assert prepare_desktop_project(agents, first.context, original, captured)
    assert len(calls) == 1 and scope is agents.scope_for(first.context, original)
    assert prepare_desktop_project(agents, second.context, second.request(service), second.workbench)
    other_scope = agents.scope_for(second.context, second.request(service))
    assert scope.resolve("Sword").decision.translation == "正"
    assert other_scope.resolve("Sword").decision.translation == "反"
    agents.projects.revoke(first.context, first.request_id)
    assert not prepare_desktop_project(agents, first.context, original, captured)
    with pytest.raises(ValueError):
        scope.require_current()
    other_scope.require_current()
    agents.projects.close_project_id(second.context.project_id)
    assert not agents.projects.has_binding(second.context, second.request(service))
    with pytest.raises(ValueError):
        other_scope.require_current()


@pytest.mark.parametrize("reason", ["headless", "foreign", "owner", "opening", "empty", "changed", "off"])
def test_unavailable_selection_does_not_enable_an_investigation(desktop, reason):
    runtime, service, agents = desktop
    project = _project(runtime, 1, "正")
    workbench, context = project.workbench, project.context
    if reason == "headless":
        agents = SimpleNamespace(desktop=False, projects=agents.projects)
    elif reason == "foreign":
        workbench.active_version_identity = ("other", "variant-1")
    elif reason == "owner":
        workbench.runtime_context = replace(context, owner_id="someone-else")
    elif reason == "opening":
        workbench.project_opening = True
    elif reason == "empty":
        service.transact(context, lambda state: state["ingress"][0]["selection"].update(selected_entry_ids=[]))
        workbench.selected_entries = tuple(workbench.collection)
    elif reason == "changed":
        workbench = capture_desktop_project(workbench)
        project.workbench.collection.add(make_entry("other"))
    elif reason == "off":
        agents.enabled = False
    request = project.request(service)
    assert not prepare_desktop_project(agents, context, request, workbench)
    assert not agents.projects.has_binding(context, request)


@pytest.mark.parametrize("factory", [None, lambda _project, _variant: None])
def test_missing_or_unavailable_terms_never_grants_lookup(desktop, factory):
    runtime, service, agents = desktop
    project = _project(runtime, 1, "正")
    project.workbench.effective_terminology_factory = factory
    request = project.request(service)
    assert prepare_desktop_project(agents, project.context, request, project.workbench)
    assert agents.grants_for(project.context, request) == QUERY_NAMES - {"lookup_terminology"}
    project.workbench.collection.add(make_entry("not-submitted"))
    assert not prepare_desktop_project(agents, project.context, request, project.workbench)
    with pytest.raises(ValueError):
        agents.scope_for(project.context, request)


def test_reopening_with_feature_off_restores_history_only(desktop):
    runtime, service, agents = desktop
    project = _project(runtime, 1, "正")
    _with_terms(project)
    request = project.request(service)
    assert prepare_desktop_project(agents, project.context, request, project.workbench)
    done = _completion(service, project)
    assert not project.start(service)["is_error"]
    assert done.wait(8)
    agents.projects.close_project(project.context)
    agents.enabled = False
    request = project.request(service)
    assert prepare_desktop_project(agents, project.context, request, project.workbench)
    assert "正" in project.page(service, request.dispatches[0])


def test_project_deletion_blocks_rebinding_old_snapshots_and_failure_allows_rechecking(desktop, monkeypatch):
    runtime, service, agents = desktop
    project = _project(runtime, 1, "正")
    other = _project(runtime, 2, "反")
    other_request = other.request(service)
    _with_terms(other)
    assert prepare_desktop_project(agents, other.context, other_request, other.workbench)
    other_scope = agents.scope_for(other.context, other_request)
    request = project.request(service)
    captured = capture_desktop_project(project.workbench)
    state = service.state(project.context)
    monkeypatch.setattr(service, "state", lambda *_: pytest.fail("unnecessary session reread"))

    def establish():
        return prepare_desktop_project(agents, project.context, request, captured, state=state)

    assert establish()
    scope = agents.scope_for(project.context, request)
    with pytest.raises(OSError):
        with agents.projects.deletion_scope(project.context.project_id):
            assert not establish()
            raise OSError("permission lost before deletion")
    with pytest.raises(ValueError):
        scope.require_current()
    assert establish()
    with agents.projects.deletion_scope(project.context.project_id):
        assert not establish()
        assert other_scope.resolve("Sword").decision.translation == "反"
    assert not establish()
    assert agents.scope_for(other.context, other_request) is other_scope


def test_closed_registry_cannot_accept_a_late_worker_capture(desktop):
    runtime, service, agents = desktop
    project = _project(runtime, 1, "正")
    request = project.request(service)
    captured = capture_desktop_project(project.workbench)
    assert prepare_desktop_project(agents, project.context, request, captured)
    agents.projects.close()
    assert not agents.projects.has_binding(project.context, request)
    assert not prepare_desktop_project(agents, project.context, request, captured)


def test_paged_reader_keeps_original_project_after_switch_and_rechecks_storage_token(desktop, tmp_path):
    runtime, service, agents = desktop
    store, collection, rows = paged_project(tmp_path)
    workbench = SimpleNamespace(
        collection=collection,
        active_slot=SimpleNamespace(collection=collection, source_id="books"),
        active_key="books",
        active_version_identity=("foreign", "variant"),
    )
    assert capture_desktop_project(workbench) is None
    workbench.active_version_identity = ("project", "variant")
    owner = RequestContext("owner", project_id="project", variant_id="variant")
    assert runtime.use_cases.resolve("gui_session_commands").create_and_activate("Books", owner).is_success
    session = runtime.use_cases.resolve("session_lifecycle").active.aggregate.ref
    context = replace(owner, session_id=session.identity.value)
    selected = rows[110]  # Outside the first page of the real project database.
    service.accept_input(context, "review", selection={"selected_entry_ids": [ai_entry_key(selected)]})
    batch = service.prepare_batch(context)
    state = apply_routing_fixture(service, context, batch.batch_id, _proposal(batch))
    (request,) = service.requests(state)
    captured = capture_desktop_project(workbench)
    assert prepare_desktop_project(agents, context, request, captured)
    scope = agents.scope_for(context, request)
    workbench.active_version_identity = ("other", "variant")
    workbench.active_slot = workbench.collection = None
    assert scope.keys == (selected.identity,)
    assert scope.read(scope.keys)[0].entry_key == selected.identity
    with project_connection(store.path, write=True) as connection:
        connection.execute("UPDATE project SET revision = revision + 1")
    with pytest.raises(ValueError):
        scope.read(scope.keys)
    assert not prepare_desktop_project(agents, context, request, captured)
