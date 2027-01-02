"""Exercise desktop mod operations through the workbench SDK, entirely offline."""

from contextlib import closing
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from tests.application.mod_tasks.test_release import _Nexus, _Remote
from tests.application.nexus.test_nexus_release import ACCOUNT, UPLOAD
from tests.integration.workbench_api.desktop import desktop
from tests.integration.workbench_api.test_workbench_scripts import Loopback, run_script
from tests.plugin_fixtures import write_plugin
from transbridge import sdk as tb
from transbridge.application.mod_tasks import catalog as mod_actions
from transbridge.application.nexus.contracts import GAME_DOMAIN, NexusAccount
from transbridge.desktop_actions import catalog as workbench_actions
from transbridge.ui.coordinators.workbench_bridge import WorkbenchBridge

pytestmark = pytest.mark.integration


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


def _perform(app, loopback, launch, action, args):
    def script():
        # Each script uses a new SDK connection to the same running workbench.
        with loopback.connect(launch) as client:
            task = client.ops.tasks.start(action, args, operation_id=tb.new_operation_id())
            return task.wait()

    return run_script(app, script)


@pytest.fixture
def invoke(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch, sample=True) as (app, host, _, bridge, loopback):
        host.workbench.app_runtime.use_cases.register("nexus_config", _OfflineNexus())
        launch = bridge.start()

        def call(action, *, expected_error=None, **args):
            if expected_error:
                with pytest.raises(tb.WorkbenchError) as exc:
                    _perform(app, loopback, launch, action, args)
                assert exc.value.code == expected_error
                return
            task = _perform(app, loopback, launch, action, args)
            assert task.status == "completed" and task.action == action, task
            return task.id, task.result

        yield call


def test_sdk_exposes_complete_descriptions_and_parameter_schemas(tmp_path, monkeypatch):
    with desktop(tmp_path, monkeypatch, sample=True) as (app, _, _, bridge, loopback):
        launch = bridge.start()

        def script():
            with loopback.connect(launch) as client:
                return client.ops.tasks.actions()

        assert run_script(app, script) == tb.Record(mod_actions.describe() | workbench_actions.describe())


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
    assert (preview.page, preview.metadata.name, preview.metadata.version) == ("Translation", "Patch", "2.0")
    assert preview.metadata.changelog == "Second release"
    invoke("nexus.publish", expected_error="INVALID_ARGUMENT", preview_task_id=preview_id, confirmed=False)
    assert not remote.writes and not service.journal().list_records(ACCOUNT.account_id)
    args = {"preview_task_id": preview_id, "confirmed": True}
    _, receipt = invoke("nexus.publish", **args)
    assert receipt["published"] and receipt["status"] == "done"
    assert (receipt["file_id"], receipt["version_id"]) == ("8", "200")
    assert remote.uploaded == archive_path.read_bytes()
    _, history = invoke("nexus.releases", release_id=receipt["release_id"])
    assert [entry["release_id"] for entry in history["records"]] == [receipt["release_id"]]
    assert UPLOAD not in str((preview, receipt, history))
    invoke("nexus.publish", expected_error="TASK_CONSUMED", **args)
    assert remote.writes == ["upload", "file", "changelog"]
    assert len(service.journal().list_records(ACCOUNT.account_id)) == 1


def test_same_window_does_not_share_private_review_tasks_between_launches(tmp_path, monkeypatch):
    archive = _installer(tmp_path / "new.zip", "Armor", "Steel armor")
    with desktop(tmp_path, monkeypatch, sample=True) as (app, host, _, bridge, loopback):
        launch = bridge.start()
        task = _perform(app, loopback, launch, "fomod.analyze", {"new_archive": archive, "scope": "xml"})
        assert task.result.total == 2
        peer = Loopback()
        with closing(
            WorkbenchBridge(host.context, host.workbench.preview, host.workbench, transport_factory=peer)
        ) as other:
            other_launch = other.start()
            with pytest.raises(tb.WorkbenchError) as exc:
                _perform(app, peer, other_launch, "fomod.review", {"task_id": task.id})
            assert exc.value.code == "TASK_NOT_FOUND"
            assert "Steel armor" not in str(exc.value)
        review = _perform(app, loopback, launch, "fomod.review", {"task_id": task.id})
        assert "Steel armor" in {row.original for row in review.result.rows}
