# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One runtime, separate project Sessions, real tasks and a pair of scripted model clients."""

from dataclasses import dataclass, replace
import json
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.application.assistant_requests.test_request_repository import _proposal
from tests.application.translation.test_terminology_run_snapshot import _ready
from tests.conftest import make_entry
from tests.routing_fixtures import apply_routing_fixture
from tests.smart_assistant.agents.test_agent_loop import Script, call
from transbridge.application.assistant_agents.capabilities import DELEGATE
from transbridge.application.assistant_requests.agent_delegation import admit_delegation
from transbridge.application.assistant_requests.agent_results import read_agent_result
from transbridge.application.assistant_requests.models import RequestError
from transbridge.application.contracts import RequestContext
from transbridge.application.terminology.identity import term_id
from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.application.translation.entry_alias import ai_entry_key
from transbridge.application.translation.terminology_run_snapshot import TerminologyRunSnapshotError
from transbridge.bootstrap.composition import build_runtime
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.persistence.v2.ids import SessionId, SessionRef
from transbridge.smart_assistant.agents.agent_templates import AgentTemplates
from transbridge.smart_assistant.context_budget import ContextBudget

TOOLS = ("query_scoped_entries", "read_entries", "lookup_terminology")


@dataclass
class Project:
    context: RequestContext
    request_id: str
    workbench: object
    terminology: object
    current: Event

    def authorize(self, projects):
        projects.authorize(
            self.context,
            self.request_id,
            workbench=self.workbench,
            terminology=self.terminology,
            tools=TOOLS,
            current=self.current.is_set,
        )

    def request(self, service):
        return next(r for r in service.requests(service.state(self.context)) if r.request_id == self.request_id)

    def start(self, service):
        session = self.context.session_id
        service.scheduler.activate(session, "view")
        admission = service.scheduler.select_next_turn(
            session, "view", (self.request(service),), allowed_tools=(DELEGATE,)
        ).admission
        task = {"goal": "Check named terms", "item_ids": ["answer"], "tools": list(TOOLS), "template": "terms"}
        parent = {
            "role": "assistant",
            "content": "",
            "control_turn_id": admission.turn_id,
            "message_id": uuid4().hex,
            "tool_calls": [{"id": "call", "name": DELEGATE, "arguments": {"tasks": [task]}}],
        }
        receipt = admit_delegation(
            service, self.context, admission, parent, service.agent_runtime.for_request(self.context, admission)
        )
        service.scheduler.release(admission)
        return receipt

    def page(self, service, dispatch):
        return read_agent_result(
            service,
            self.context,
            self.request_id,
            run_id=dispatch.run_id,
            version=dispatch.last_sequence,
            offset=0,
            limit=8000,
        )["text"]


def _project(runtime, number, translation):
    project, variant = f"project-{number}", "variant-1"
    owner = RequestContext("owner", project_id=project, variant_id=variant)
    commands = runtime.use_cases.resolve("gui_session_commands")
    result = commands.create_and_activate(project, owner)
    assert result.is_success, result.diagnostics
    session = runtime.use_cases.resolve("session_lifecycle").active.aggregate.ref
    context = replace(owner, session_id=session.identity.value)
    row = make_entry("shared", "Sword", translation)
    collection = TranslationEntryCollection([row])
    workbench = SimpleNamespace(
        collection=collection,
        active_slot=SimpleNamespace(collection=collection, source_id="source"),
        active_key="slot",
        active_version_identity=(project, variant),
    )
    terms = _ready("t1", "same", translation)
    (decision,) = terms.decisions
    term = replace(
        decision,
        project_id=project,
        term_id=term_id(project_id=project, variant_id=variant, scope=decision.scope, original="Sword"),
    )
    snapshot = replace(terms, local_project_id=project, decisions=(term,))
    terminology = SimpleNamespace(snapshot=lambda *_args: snapshot)
    service = commands.assistant_requests
    service.accept_input(context, "review", selection={"selected_entry_ids": [ai_entry_key(row)]})
    batch = service.prepare_batch(context)
    state = apply_routing_fixture(service, context, batch.batch_id, _proposal(batch))
    active = Event()
    active.set()
    return Project(context, state["requests"][-1]["request_id"], workbench, terminology, active)


def _respond(messages):
    if messages[-1]["role"] == "user":
        return call("query_scoped_entries", {})
    rows = json.loads(messages[-1]["content"])["entries"]
    if messages[-1]["name"] == "query_scoped_entries":
        return call("read_entries", {"entry_keys": [rows[0]["entry_key"]]}, "read")
    if messages[-1]["name"] == "read_entries":
        return call("lookup_terminology", {"term": rows[0]["original"]}, "term")
    entry = json.loads(messages[-3]["content"])["entries"][0]
    assert rows[0]["translation"] == entry["translation"]
    findings = [{"reason": rows[0]["translation"], "evidence_ids": [entry["evidence_id"], rows[0]["evidence_id"]]}]
    return call("finish_agent", {"findings": findings, "gaps": []}, "finish")


def _runtime(tmp_path, factory, budget, *, enabled=True):
    directory = tmp_path / "templates"
    directory.mkdir(exist_ok=True)
    (directory / "terms.toml").write_text(
        '[meta]\nversion = "1"\n[tools]\nallowed = ' + json.dumps(TOOLS), encoding="utf-8"
    )
    return build_runtime(
        settings={
            "persistence_v2_root": tmp_path / "v2",
            "ui_config_path": tmp_path / "prefs.json",
            "translation_memory_root": tmp_path / "memory",
        },
        use_cases={
            "assistant_agent_resources": {
                "projects_enabled": True,
                "templates": AgentTemplates(directory),
                "enabled": enabled,
                "client_factory": factory,
                "window": ContextBudget(output_reserve=200),
                "outbound": budget,
            }
        },
    )


def _completion(service, project):
    done = Event()

    def observe(session):
        if session == project.context.session_id:
            request = project.request(service)
            if request.dispatches and not request.unsettled:
                done.set()

    service.subscribe(observe)
    return done


@pytest.mark.parametrize("capacity", [1, 2])
def test_shared_budget_separate_readers_and_directional_approval_survive_session_switch(tmp_path, capacity):
    release = Event()
    full = Event()
    clients = []
    outbound = AiRequestBudget(capacity)

    def respond(messages):
        if outbound.snapshot().in_flight == capacity:
            full.set()
        assert release.wait(10)
        return _respond(messages)

    def factory():
        client = Script(respond)
        clients.append(client)
        return client

    runtime = _runtime(tmp_path, factory, outbound)
    try:
        projects = runtime.use_cases.resolve("assistant_agent_projects")
        service = runtime.use_cases.resolve("gui_session_commands").assistant_requests
        first = _project(runtime, 1, "正")
        second = _project(runtime, 2, "反")
        assert service.agent_runtime.projects is projects
        events = []
        unsubscribe = projects.subscribe(lambda: events.append(True))
        first.authorize(projects)
        second.authorize(projects)
        assert not projects.result_candidates(second.context, second.request_id)
        finished = [_completion(service, p) for p in (first, second)]
        assert not first.start(service)["is_error"]
        assert not second.start(service)["is_error"]
        assert full.wait(5)
        release.set()
        assert all(done.wait(12) for done in finished)
        assert len(clients) == 2 and outbound.snapshot().peak_in_flight == capacity
        one, two = (p.request(service).dispatches[0] for p in (first, second))
        assert one.delegation.template == two.delegation.template == "terms"
        assert one.delegation.template_version == two.delegation.template_version == "1"
        assert one.status == two.status == "completed", (one, two, service.state(first.context)["agent_results"])
        for project, dispatch, included, excluded in ((first, one, "正", "反"), (second, two, "反", "正")):
            page = project.page(service, dispatch)
            assert included in page and excluded not in page
            usage = service.state(project.context)["agent_usage"]
            assert len(usage) == 4 and {r["run_id"] for r in usage.values()} == {dispatch.run_id}
        with pytest.raises(RequestError):
            second.page(service, one)
        (candidate,) = projects.result_candidates(second.context, second.request_id)
        assert candidate["context"] == first.context and candidate["index"] == 0 and "正" not in str(candidate)

        def grant(index=0, version=one.last_sequence):
            return projects.authorize_result(
                first.context,
                first.request_id,
                run_id=one.run_id,
                version=version,
                index=index,
                target=second.context,
                target_request_id=second.request_id,
            )

        with pytest.raises(ValueError):
            grant(1)
        with pytest.raises(RequestError):
            grant(version=one.last_sequence + 1)
        token = grant()
        with pytest.raises(PermissionError):
            projects.revoke_result(second.context, token)
        with pytest.raises(PermissionError):
            projects.summary_material(first.context, first.request_id, [token])
        (shared,) = projects.summary_material(second.context, second.request_id, [token])
        assert shared["finding"]["reason"] == "正" and shared["material_only"]
        projects.revoke_result(first.context, token)
        with pytest.raises(PermissionError):
            projects.summary_material(second.context, second.request_id, [token])
        token = grant()
        assert len(events) == 2
        old = projects.scope_for(first.context, first.request(service))
        projects.revoke(first.context, first.request_id)
        assert len(events) == 3
        unsubscribe()
        first.authorize(projects)
        with pytest.raises(ValueError):
            old.require_current()
        with pytest.raises(PermissionError):
            projects.summary_material(second.context, second.request_id, [token])
        token = grant()
        first.current.clear()
        with pytest.raises(ValueError):
            projects.summary_material(second.context, second.request_id, [token])
        assert not projects.result_candidates(second.context, second.request_id)
        assert "反" in second.page(service, two)
    finally:
        release.set()
        runtime.close()

    reopened = _runtime(tmp_path, lambda: pytest.fail("unexpected send"), outbound, enabled=False)
    try:
        projects = reopened.use_cases.resolve("assistant_agent_projects")
        service = reopened.use_cases.resolve("gui_session_commands").assistant_requests
        with pytest.raises(RequestError):
            first.page(service, one)
        service.ensure_recovered(first.context)
        service.ensure_recovered(second.context)
        first.current.set()
        first.authorize(projects)
        second.authorize(projects)
        assert "正" in first.page(service, one) and "反" in second.page(service, two)
        with pytest.raises(PermissionError):
            projects.summary_material(second.context, second.request_id, [token])
        lifecycle = reopened.use_cases.resolve("session_lifecycle")
        deletion = lifecycle.delete(SessionRef(SessionId(first.context.session_id)), first.context)
        assert deletion.is_success, deletion.diagnostics
        assert not projects.result_candidates(second.context, second.request_id)
        assert "反" in second.page(service, two)
    finally:
        reopened.close()


def test_close_one_project_during_send_cancels_only_its_client(tmp_path):
    class Client(Script):
        def __init__(self):
            super().__init__(self.send)
            self.started = Event()
            self.release = Event()
            self.cancelled = False

        def send(self, messages):
            self.started.set()
            assert self.release.wait(10)
            return _respond(messages)

        def cancel(self):
            self.cancelled = True
            self.release.set()

    clients = [Client(), Client()]
    runtime = _runtime(tmp_path, iter(clients).__next__, AiRequestBudget(2))
    try:
        projects = runtime.use_cases.resolve("assistant_agent_projects")
        service = runtime.use_cases.resolve("gui_session_commands").assistant_requests
        first = _project(runtime, 1, "正")
        second = _project(runtime, 2, "反")
        finished = [_completion(service, p) for p in (first, second)]
        for project, client in zip((first, second), clients):
            project.authorize(projects)
            assert not project.start(service)["is_error"]
            assert client.started.wait(6)
        projects.close_project(first.context)
        assert clients[0].cancelled and not clients[1].cancelled
        clients[1].release.set()
        assert all(done.wait(8) for done in finished)
        assert first.request(service).dispatches[0].status == "cancelled"
        assert second.request(service).dispatches[0].status == "completed"
        assert len(clients[0].sent) == 1 and len(clients[1].sent) == 4
        assert not projects.result_candidates(second.context, second.request_id)
    finally:
        for client in clients:
            client.release.set()
        runtime.close()


def test_unbound_mismatched_and_changed_projects_have_no_fallback(tmp_path):
    runtime = _runtime(tmp_path, lambda: pytest.fail("unexpected send"), AiRequestBudget(1))
    try:
        projects = runtime.use_cases.resolve("assistant_agent_projects")
        service = runtime.use_cases.resolve("gui_session_commands").assistant_requests
        first = _project(runtime, 1, "正")
        second = _project(runtime, 2, "反")
        with pytest.raises(PermissionError):
            replace(first, workbench=second.workbench).authorize(projects)
        with pytest.raises(TerminologyRunSnapshotError):
            replace(first, terminology=second.terminology).authorize(projects)
        second.authorize(projects)
        assert first.start(service)["is_error"]
        assert not first.request(service).dispatches
        first.authorize(projects)
        request = first.request(service)
        with pytest.raises(PermissionError):
            projects.scope_for(first.context, replace(request, revision=request.revision + 1))
        with pytest.raises(PermissionError):
            projects.scope_for(first.context, replace(request, lease_epoch=request.lease_epoch + 1))
        with pytest.raises(PermissionError):
            projects.scope_for(second.context, request)
        first.workbench.collection.add(make_entry("new"))
        with pytest.raises(ValueError):
            projects.scope_for(first.context, request)
        assert projects.scope_for(second.context, second.request(service)).resolve("Sword").decision.translation == "反"
    finally:
        runtime.close()
