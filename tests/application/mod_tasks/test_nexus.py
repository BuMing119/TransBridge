# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline tests of the common Nexus commands used by the desktop assistants."""

from dataclasses import replace
from io import BytesIO
import json
from types import SimpleNamespace
from zipfile import ZipFile

from jsonschema import Draft202012Validator
import pytest

from tests.application.projects.test_lifecycle import _active, _context, _harness, _refs
from transbridge.application.mod_tasks.nexus import ACTIONS, Downloaded, execute
from transbridge.application.mod_tasks.types import TaskError
from transbridge.application.nexus.catalog import TeamMod, TeamPage
from transbridge.application.nexus.checks import NexusChecks
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError
from transbridge.application.nexus.downloads import WebDownloadRequired, save_download
from transbridge.application.nexus.observations import Observation
from transbridge.application.nexus.progress import TrackedProject
from transbridge.application.projects.nexus_binding import NexusBindingCommands, project_nexus_binding

_PRIVATE = "https://cdn.invalid/file?signature=private"
_ORIGINAL = {"kind": "original", "page_id": 11, "file_id": "original", "source_ids": ["one.esp"]}
_TARGET = {"kind": "translation", "page_id": 22, "file_id": "translation", "source_ids": []}
_VERSION = {"page_id": 11, "file_id": "original", "version_id": "v2"}


class _Catalog:
    def __init__(self):
        self.offline = False
        self.publish = True
        self.versions_list = (
            FileVersion("original", "v2", "2.0", "2", "123"),
            FileVersion("original", "v1", "1.0", "1", "122"),
        )

    def lookup(self, page_id, *, verify_owner):
        assert not self.offline, "cache reads must not use the network"
        return ModPage(
            page_id,
            f"mod-{page_id}",
            "My Mod",
            author="private",
            description=_PRIVATE,
            can_publish=verify_owner and page_id == 22 and self.publish,
        )

    def team(self, page=1, *, page_size=20):
        item = TeamMod(self.lookup(22, verify_owner=True), "owner")
        return TeamPage((item,), page, page_size, 3)

    def files(self, mod_id):
        return (ModFile(mod_id, "original" if mod_id == "mod-11" else "translation", "Same Name"),)

    def versions(self, file_id):
        assert file_id == "original"
        return self.versions_list


class _Cache:
    def __init__(self):
        self.items = {}

    def get(self, key):
        return self.items.get(key, Observation())

    def put(self, key, observation, *, started_at):
        self.items[key] = observation


@pytest.fixture
def run():
    active = _active(*_refs("project", "variant"))
    active.project.envelope.data["sources"] = [
        {"source_id": "one.esp", "fingerprint": "a" * 64, "display_name": "Main.esp"},
        {"source_id": "two", "fingerprint": "b" * 64, "location": "private/Other.esp"},
    ]
    harness = _harness(active, {})
    commands = NexusBindingCommands(harness.service, _context())
    catalog, cache = _Catalog(), _Cache()
    account = NexusAccount(909, "private")

    def context():
        return SimpleNamespace(
            nexus_commands=commands,
            active_version_identity=("project", "variant"),
            project_revision=commands.capture().project_revision,
            variant_revision=0,
            nexus_binding=project_nexus_binding(harness.service.active.project),
        )

    def project(project_id):
        view = context()
        return TrackedProject(
            project_id, "private", view.project_revision, "variant", view.nexus_binding, (("one.esp", "Main.esp"),)
        )

    projects = SimpleNamespace(nexus_project=project)
    services = SimpleNamespace(
        config=SimpleNamespace(authorized_account=lambda generation: account if generation == 7 else None),
        catalog=lambda generation: catalog,
        checks=lambda generation: NexusChecks(projects, catalog, cache, None, account.account_id),
        projects=projects,
    )
    return SimpleNamespace(
        nexus=services,
        generation=7,
        project_id="project",
        variant_id="variant",
        ui=lambda fn: fn(context()),
        commit=lambda fn: fn(),
        check=lambda: None,
        cancelled=lambda: False,
        progress=lambda text: None,
    )


def _call(run, action, params=None):
    params = params or {}
    Draft202012Validator(ACTIONS[action].schema()).validate(params)
    result = execute(run, action, params)
    public = json.dumps(result.data)
    assert "private" not in public and "account_id" not in public and "signature" not in public
    return result


def test_browse_and_select_by_id_without_project_changes(run):
    catalog = run.nexus.catalog(7)
    catalog.versions_list = (replace(catalog.versions_list[0], name=_PRIVATE), catalog.versions_list[1])
    page = _call(run, "nexus.team", {"page_size": 1, "page": 2}).data
    assert page["has_next"] and page["items"] == [{"page_id": 22, "name": "My Mod", "affiliation": "owner"}]
    mine = _call(run, "nexus.lookup", {"page_id": 22}).data
    assert mine["can_publish"] and mine["files"][0]["file_id"] == "translation"
    original = _call(run, "nexus.lookup", _VERSION)
    assert original.data["latest_version_id"] == "v2" and not original.data["can_publish"]
    assert original.private.version.version_id == "v2"
    assert original.private.file.file_id == "original"
    assert [v["version_id"] for v in original.data["versions"]] == ["v2", "v1"]
    assert _call(run, "nexus.bindings").data == {
        "sources": [{"source_id": "one.esp", "name": "Main.esp"}, {"source_id": "two", "name": "Other.esp"}],
        "tracks": [],
        "targets": [],
    }


@pytest.mark.parametrize("override", [{"page_id": 22}, {"file_id": "unknown"}, {"version_id": "removed"}])
def test_wrong_selection_never_downloads(run, override, tmp_path):
    with pytest.raises(TaskError) as error:
        _call(run, "nexus.download", {**_VERSION, **override, "output_dir": str(tmp_path)})
    assert error.value.code in {"FILE_NOT_FOUND", "VERSION_NOT_FOUND"}
    assert not list(tmp_path.iterdir())


def test_download_receipt_detects_replacement_before_migration(run, tmp_path):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("Main.esp", b"sample")
    data = buffer.getvalue()
    catalog = run.nexus.catalog(7)
    catalog.versions_list = (replace(catalog.versions_list[0], size_in_bytes=len(data)),)

    def download(version, directory, *, cancelled, progress):
        assert not cancelled()
        return save_download(version, directory, lambda write: write(data), checkpoint=run.check, progress=progress)

    run.nexus.downloader = lambda generation: SimpleNamespace(download=download)
    params = {**_VERSION, "output_dir": str(tmp_path)}
    receipt = _call(run, "nexus.download", params)
    package = receipt.private
    assert isinstance(package, Downloaded) and package.selection.version == catalog.versions_list[0]
    assert str(package.path) == receipt.data["path"]
    package.check()
    with pytest.raises(TaskError, match="同名"):
        _call(run, "nexus.download", params)
    replacement = tmp_path / "replacement.zip"
    replacement.write_bytes(b"X" * len(data))
    replacement.replace(package.path)
    with pytest.raises(TaskError, match="变化"):
        package.check()


def test_download_failure_exposes_only_official_files_page(run, tmp_path):
    def download(*_args, **_kwargs):
        raise WebDownloadRequired(_PRIVATE)

    run.nexus.downloader = lambda generation: SimpleNamespace(download=download)
    with pytest.raises(TaskError) as error:
        _call(run, "nexus.download", {**_VERSION, "output_dir": str(tmp_path)})
    assert error.value.code == "WEB_DOWNLOAD_REQUIRED" and "private" not in str(error.value)
    assert "https://www.nexusmods.com/skyrimspecialedition/mods/11?tab=files&file_id=123" in str(error.value)


def test_status_is_local_and_live_check_reuses_account_scoped_cache(run):
    _call(run, "nexus.bind", _ORIGINAL)
    _call(run, "nexus.adapt", {**_VERSION, "version_id": "v1", "source_ids": ["one.esp"]})
    catalog = run.nexus.catalog(7)
    catalog.offline = True
    assert _call(run, "nexus.status").data["details"][0]["checked_at"] is None
    catalog.offline = False
    live = _call(run, "nexus.check").data
    assert live["cached"] is False
    assert live["details"][0]["original"] == {
        "page": 11,
        "file": "original",
        "latest": "2.0",
        "adapted": "1.0",
        "status": "有更新",
    }
    catalog.offline = True
    assert _call(run, "nexus.status").data == {**live, "cached": True}
    run.generation = 8
    with pytest.raises(TaskError, match="连接"):
        _call(run, "nexus.status")


def test_tracking_retries_preserve_evidence_and_unbinding_is_exact(run):
    _call(run, "nexus.bind", _ORIGINAL)
    _call(run, "nexus.adapt", {**_VERSION, "source_ids": ["one.esp"]})
    assert _call(run, "nexus.bind", _TARGET).data == {"project_revision": 3}
    assert _call(run, "nexus.bind", _ORIGINAL).data == {"project_revision": 3}
    linked = _call(run, "nexus.bindings").data
    assert linked["tracks"][0]["adapted_version_id"] == "v2"
    assert linked["targets"][0]["page_id"] == 22
    with pytest.raises(TaskError, match="匹配"):
        _call(run, "nexus.unbind", {**_TARGET, "file_id": "wrong"})
    assert _call(run, "nexus.bindings").data == linked
    run.nexus.catalog(7).offline = True
    _call(run, "nexus.unbind", _ORIGINAL)
    assert _call(run, "nexus.bindings").data == {**linked, "tracks": []}
    _call(run, "nexus.unbind", _TARGET)
    assert run.ui(lambda ctx: ctx.nexus_binding) is None


def test_no_publish_permission_stale_account_and_unknown_sources_never_bind(run):
    run.nexus.catalog(7).publish = False
    with pytest.raises(TaskError, match="发布权限"):
        _call(run, "nexus.bind", _TARGET)
    with pytest.raises(TaskError, match="工程源文件"):
        _call(run, "nexus.bind", {**_ORIGINAL, "source_ids": ["absent"]})
    run.generation = 8
    with pytest.raises(TaskError, match="账号"):
        _call(run, "nexus.bind", _ORIGINAL)
    assert run.ui(lambda ctx: ctx.project_revision) == 0


def test_cached_data_after_failed_refresh_is_uncertain(run):
    _call(run, "nexus.bind", _ORIGINAL)
    _call(run, "nexus.check")

    def unavailable(file_id):
        raise NexusError(_PRIVATE)

    run.nexus.catalog(7).versions = unavailable
    row = _call(run, "nexus.check").data["details"][0]
    assert row["check_failed"] and row["original"]["status"] == "检查失败"


@pytest.mark.parametrize("directory", ["relative/path", _PRIVATE])
def test_invalid_download_path_is_rejected_before_network(run, directory):
    run.nexus.catalog(7).offline = True
    with pytest.raises(TaskError) as error:
        _call(run, "nexus.download", {**_VERSION, "output_dir": directory})
    assert "private" not in str(error.value)


def test_project_change_during_lookup_does_not_replace_other_edit(run):
    catalog = run.nexus.catalog(7)
    original = catalog.files

    def concurrent_edit(mod_id):
        catalog.files = original
        _call(run, "nexus.bind", _ORIGINAL)
        return original(mod_id)

    catalog.files = concurrent_edit
    with pytest.raises(TaskError, match="工程已更改"):
        _call(run, "nexus.bind", _TARGET)
    binding = _call(run, "nexus.bindings").data
    assert binding["tracks"][0]["file_id"] == "original" and not binding["targets"]
