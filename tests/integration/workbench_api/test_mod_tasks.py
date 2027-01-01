"""Exercise the same desktop mod operations through both AI clients, entirely offline."""

from types import SimpleNamespace
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from tests.application.assistant_requests.test_request_repository import _proposal
from tests.application.mod_tasks.test_release import _Nexus, _Remote
from tests.application.nexus.test_nexus_release import ACCOUNT, UPLOAD
from tests.integration.workbench_api.test_workbench_scripts import _connected_workbench, run_script
from tests.plugin_fixtures import write_plugin
from tests.routing_fixtures import apply_routing_fixture
from transbridge import sdk as tb
from transbridge.application.assistant_requests.operation_confirmation import operation_confirmation
from transbridge.application.nexus.contracts import GAME_DOMAIN, NexusAccount
from transbridge.application.tasks import TaskRuntime
from transbridge.bootstrap.adapters import SystemClock, UuidGenerator
from transbridge.bootstrap.runtime import UseCaseRegistry
from transbridge.config.text_encoding import TextEncodings
from transbridge.smart_assistant.card_approval import CardApproval
from transbridge.smart_assistant.request_execution import RequestExecutionGate
from transbridge.smart_assistant.tool_registry import ToolRegistry
from transbridge.smart_assistant.tools import ExecutionContext, execute_with_guardrails, register_all
from transbridge.ui.coordinators.mod_tasks import ModTasks

pytestmark = pytest.mark.integration
pytest_plugins = ["tests.application.assistant_requests.test_request_repository"]


class _OfflineNexus:
    """Keep the real Nexus service and catalogue, replacing only account and HTTP access."""

    account = NexusAccount(123, "Synthetic account")
    generation = 7

    def is_current(self, generation):
        return generation == self.generation

    def client(self, *, generation):
        assert self.is_current(generation)
        return self

    def validate(self):
        return self.account

    def request(self, method, path, *, params):
        assert (method, path) == ("GET", "/team-mods")
        assert params == {"game_id": "1704", "page": 1, "page_size": 5}
        mod = {
            "id": "test-mod",
            "game_scoped_id": "42",
            "game": {"id": "1704", "domain_name": GAME_DOMAIN},
            "name": "Synthetic mod",
        }
        return {
            "data": {"mods": [{"mod": mod, "affiliation": "owner"}]},
            "meta": {"page": 1, "page_size": 5, "total_count": 1},
        }


def _assistant_request(composed, app, ctx):
    _, service, request = composed
    selection = {"active_version_identity": list(ctx.active_version_identity)}
    service.accept_input(request, "检查模组并处理更新", selection=selection)
    batch = service.prepare_batch(request)
    proposal = _proposal(batch)
    proposal["directives"][0]["items"][0]["kind"] = "execution"
    state = apply_routing_fixture(service, request, batch.batch_id, proposal)
    service.scheduler.activate(request.session_id, "view")
    turn = service.scheduler.select_next_turn(
        request.session_id,
        "view",
        service.requests(state),
        allowed_tools=(
            "fomod_analyze",
            "fomod_review",
            "fomod_resume",
            "nexus_team",
            "nexus_preview_package",
            "nexus_package",
            "nexus_preview_release",
            "nexus_publish",
            "nexus_releases",
        ),
    )

    def assistant(action, args, *, check_card=None):
        name = action.replace(".", "_")
        spec = ToolRegistry.get(name)
        execution = ExecutionContext(
            ctx,
            request_context=request,
            owner_id=request.owner_id,
            assistant_gate=RequestExecutionGate(service, request, turn.admission),
            assistant_required=True,
        )
        needs_card = operation_confirmation(name, args, spec).needs_card(automatic=True, plan=False)
        if check_card is not None:
            assert needs_card, f"{name} must show the release target before approval"
        if needs_card:
            step = {"tool": name, "args": args}
            approval = CardApproval([step], "react", execution)
            if check_card is not None:
                check_card(execution, step)
            approval.approve([step], execution)
            assert approval.bind(execution, step)
        return run_script(app, execute_with_guardrails, spec, args, execution)

    return assistant


@pytest.fixture
def desktop(tmp_path, monkeypatch, composed):
    with _connected_workbench(tmp_path, monkeypatch, sample=True) as (app, host, _, bridge, loopback):
        ctx = host.context
        ctx.dictionary_base_dir = tmp_path / "dictionary"
        use_cases = UseCaseRegistry({
            "project_catalog": ctx.project_catalog,
            "nexus_config": _OfflineNexus(),
            "text_encoding_defaults": SimpleNamespace(load=TextEncodings),
        })
        runtime = TaskRuntime(id_generator=UuidGenerator(), clock=SystemClock())
        host.workbench.app_runtime = SimpleNamespace(tasks=runtime, use_cases=use_cases, settings={})
        ctx.mod_tasks = ModTasks(ctx, host.workbench)
        try:
            register_all()
            launch = bridge.start()

            def codex(action, args):
                def script():
                    # Each script uses a new SDK connection to the same running workbench.
                    with loopback.connect(launch) as client:
                        tasks = client.ops.tasks
                        assert action in tasks.actions()
                        task = tasks.start(action, args, operation_id=tb.new_operation_id())
                        return task.wait()

                return run_script(app, script)

            yield codex, _assistant_request(composed, app, ctx)
        finally:
            bridge.disconnect()
            ctx.mod_tasks.close()
            runtime.close()


@pytest.fixture(params=["codex", "assistant"])
def invoke(desktop, request):
    codex, assistant = desktop

    def call(action, *, check_card=None, expected_error=None, **args):
        if request.param == "assistant":
            outcome = assistant(action, args, check_card=check_card)
            if expected_error:
                assert not outcome.success and outcome.error_code == expected_error, outcome
                return
            assert outcome.success, outcome.message
            task = outcome.data
        else:
            if expected_error:
                with pytest.raises(tb.WorkbenchError) as exc:
                    codex(action, args)
                assert exc.value.code == expected_error
                return
            task = codex(action, args)
        assert task["status"] == "completed" and task["action"] == action, task
        return task["id"], task["result"]

    return call


def _installer(path, title, description):
    with ZipFile(path, "w") as archive:
        archive.writestr("fomod/ModuleConfig.xml", "<config/>")
        archive.writestr(
            "fomod/info.xml", f"<fomod><Name>{title}</Name><Description>{description}</Description></fomod>"
        )
    return str(path)


def test_incremental_review_and_rebuild_from_separate_calls(invoke, tmp_path):
    target = tmp_path / "translated.zip"
    task_id, summary = invoke(
        "fomod.analyze",
        new_archive=_installer(tmp_path / "new.zip", "Armor", "Steel armor"),
        old_archive=_installer(tmp_path / "old.zip", "护甲", "铁甲"),
        old_original_archive=_installer(tmp_path / "old-original.zip", "Armor", "Iron armor"),
        scope="xml",
    )
    assert summary["status"] == "analysis" and summary["total"] == 2
    _, review = invoke("fomod.review", task_id=task_id)
    rows = {row["original"]: row for row in review["rows"]}
    assert rows["Armor"]["translation"] == "护甲"
    assert rows["Steel armor"]["source"] == "changed"
    assert not target.exists()
    _, result = invoke(
        "fomod.resume",
        task_id=task_id,
        output_archive=str(target),
        ai_enabled=False,
        decisions=[{"key": rows["Steel armor"]["key"], "action": "use", "text": "钢甲"}],
    )
    assert result["status"] == "published"
    with ZipFile(target) as archive:
        info = ET.fromstring(archive.read("fomod/info.xml"))
        assert (info.findtext("Name"), info.findtext("Description")) == ("护甲", "钢甲")


def test_nexus_team_uses_desktop_account_and_validates_catalogue(invoke):
    _, result = invoke("nexus.team", page=1, page_size=5)
    assert result["total"] == 1 and not result["has_next"]
    assert list(result["items"]) == [{"page_id": 42, "name": "Synthetic mod", "affiliation": "owner"}]


def test_offline_package_selects_only_previewed_files(invoke, tmp_path):
    plugin = write_plugin(tmp_path / "Translated.esp", [(0x800, "Armor", "钢甲")])
    target = tmp_path / "package.zip"
    preview_id, preview = invoke("nexus.preview_package", paths=[str(plugin)])
    assert list(preview["members"]) == [plugin.name] and not target.exists()
    _, result = invoke("nexus.package", preview_task_id=preview_id, output_path=str(target))
    assert result["file_count"] == 1
    with ZipFile(target) as archive:
        assert archive.namelist() == [plugin.name]
        assert archive.read(plugin.name) == plugin.read_bytes()


def _approve_release_card(execution, step):
    from tests.ui.tools.smart_assistant.test_confirmation_lifecycle import _view
    from tests.ui.tools.smart_assistant.test_request_lifecycle_panel import _until

    view, parent, intents, _ = _view()
    try:
        view._preview_loader.context_provider = lambda: execution
        card = view.add_tool_card(step)
        _until(card._exec_btn.isEnabled, diagnostic=card._preview._summary.text)
        summary = card._preview._summary.text()
        assert all(text in summary for text in (ACCOUNT.name, "Translation", "123", "Patch", "8", "2.0", "汉化.zip"))
        assert "Second release" in card._preview._details.toPlainText()
        card._exec_btn.click()
        assert intents == [("tool", step)]
    finally:
        view.close()
        parent.close()


def test_release_confirmation_uses_the_preview_once(invoke, tmp_path, monkeypatch):
    remote = _Remote()
    service = _Nexus(tmp_path, remote)
    monkeypatch.setattr("transbridge.bootstrap.nexus_services.NexusServices", lambda *_, **_options: service)
    archive_path = tmp_path / "汉化.zip"
    with ZipFile(archive_path, "w") as archive:
        archive.writestr("Example.esp", b"sample")
    preview_id, preview = invoke(
        "nexus.preview_release",
        page_id=123,
        file_id="8",
        archive_path=str(archive_path),
        name="Patch",
        version="2.0",
        changelog="Second release",
    )
    assert preview["ready"] and not remote.writes
    assert (preview["account"], preview["page_id"], preview["file_id"]) == (ACCOUNT.name, 123, "8")
    assert preview["archive"]["filename"] == archive_path.name
    assert not service.journal().list_records(ACCOUNT.account_id)
    args = {"preview_task_id": preview_id, "confirmed": True}
    _, receipt = invoke("nexus.publish", check_card=_approve_release_card, **args)
    assert receipt["published"] and receipt["status"] == "done"
    assert (receipt["file_id"], receipt["version_id"]) == ("8", "200")
    assert remote.uploaded == archive_path.read_bytes()
    _, history = invoke("nexus.releases", release_id=receipt["release_id"])
    assert [entry["release_id"] for entry in history["records"]] == [receipt["release_id"]]
    assert UPLOAD not in str((preview, receipt, history))
    invoke("nexus.publish", expected_error="TASK_CONSUMED", **args)
    assert remote.writes == ["upload", "file", "changelog"]
    assert len(service.journal().list_records(ACCOUNT.account_id)) == 1


def test_same_window_does_not_share_private_review_tasks_between_clients(desktop, tmp_path):
    codex, assistant = desktop
    archive = _installer(tmp_path / "new.zip", "Armor", "Steel armor")
    task = codex("fomod.analyze", {"new_archive": archive, "scope": "xml"})
    assert task.result.total == 2
    denied = assistant("fomod.review", {"task_id": task.id})
    assert not denied.success and denied.error_code == "TASK_NOT_FOUND"
    assert "Steel armor" not in str(denied.data)
