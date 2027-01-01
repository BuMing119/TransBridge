from contextlib import closing
from dataclasses import replace
import json
from uuid import uuid4
from zipfile import ZipFile

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import RequestContext
from transbridge.application.projects import ParaTranzProjectBinding, ProjectProvisioningRequest, ProjectSourceRequest
from transbridge.application.projects.nexus_binding import (
    NexusAdaptation,
    NexusBindingCommands,
    NexusProjectBinding,
    NexusTarget,
    NexusTrack,
)
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.persistence.project_store.connection import project_connection
from transbridge.persistence.project_store.format import (
    PROJECT_FILENAME,
    ProjectStorageConflict,
    UnsupportedProjectFormat,
)
from transbridge.persistence.project_store.repository import ProjectStore
from transbridge.persistence.v2.ids import ProjectRef


@pytest.fixture
def bound_project(tmp_path):
    source = write_plugin(tmp_path / "Source.esp", [(0x800, "Merchant", "Welcome")])
    services = build_persistence_v2_services(
        tmp_path / "workspace", id_factory=lambda: uuid4().hex, timestamp_factory=lambda: "now"
    )
    with closing(services):
        context = RequestContext("gui", run_id="archive")
        created = services.gui_project_commands.create_project(
            ProjectProvisioningRequest("汉化", source=ProjectSourceRequest(str(source))), context
        )
        assert created.is_success, created.diagnostics
        active = services.project_lifecycle.active
        source_id = active.project.envelope.data["sources"][0]["source_id"]
        binding = NexusProjectBinding(
            tracks=(NexusTrack(page_id=1, mod_id="42", file_id="123", source_ids=(source_id,)),),
            targets=(NexusTarget(page_id=2, mod_id="43", file_id="456", account_id=7),),
        )
        commands = NexusBindingCommands(services.project_lifecycle, context)
        saved = commands.save(binding, commands.capture(), account_id=7, verified_targets=binding.targets)
        assert saved.is_success, saved.diagnostics
        adaptation = NexusAdaptation(1, "42", "123", "88", "1.0", (source_id,))
        adapted = commands.confirm_adaptation(adaptation, commands.capture())
        assert adapted.is_success, adapted.diagnostics
        yield services, context


@pytest.mark.parametrize("with_paratranz", [False, True])
@pytest.mark.parametrize("compatible", [False, True])
def test_exported_copy_preserves_only_requested_services(bound_project, tmp_path, with_paratranz, compatible):
    services, context = bound_project
    if with_paratranz:
        binding = ParaTranzProjectBinding(73, "协作", "https://paratranz.cn", 17)
        result = services.project_remote_bindings.set_paratranz_binding(binding, context)
        assert result.is_success, result.diagnostics
    active = services.project_lifecycle.active
    original = services.projects.read_snapshot(active.project_ref)
    options = {"include_nexus": False} if compatible else {}
    archive = services.project_archive
    path = archive.export_project(str(tmp_path / "share.transbridge"), context, **options)
    with ZipFile(path) as package:
        content = package.read(PROJECT_FILENAME)
        assert (b'"nexus"' in content) is not compatible
    copy = archive.import_project(path, context, requested_name="副本", copy_on_identity_conflict=True)
    summary = ProjectStore(copy).summary()
    assert summary.identity != active.project_ref.identity
    assert summary.active_variant != active.formal_variant_ref.identity
    imported = services.projects.read_snapshot(ProjectRef(summary.identity))
    expected = dict(original.envelope.data["remote_bindings"])
    if compatible:
        del expected["nexus"]
    assert imported.envelope.data.get("remote_bindings") == (expected or None)
    assert services.project_lifecycle.active is active
    assert services.projects.read_snapshot(active.project_ref) == original


@pytest.mark.parametrize(
    "change",
    [
        lambda bindings: bindings.update(other={}),
        lambda bindings: bindings.update(nexus=[]),
        lambda bindings: bindings.update(paratranz={"project_id": 7, "token": "private-key"}),
        lambda bindings: bindings["nexus"].update(schema_version=2),
        lambda bindings: bindings["nexus"]["targets"][0].update(source_ids=["absent"]),
        lambda bindings: bindings["nexus"]["tracks"][0]["evidence"][0].update(fingerprint="0" * 64),
        lambda bindings: bindings["nexus"]["targets"][0].update(api_key="private-key"),
        lambda bindings: bindings["nexus"]["targets"][0].update(confirmed=True),
        lambda bindings: bindings["nexus"]["targets"][0].update(file_id="https://invalid/?key=private-key"),
    ],
    ids=["provider", "shape", "paratranz", "schema", "source", "evidence", "credential", "permission", "url"],
)
def test_untrusted_bindings_do_not_publish_or_change_an_open_project(bound_project, tmp_path, change):
    services, context = bound_project
    active = services.project_lifecycle.active
    original = services.projects.read_snapshot(active.project_ref)
    archive = services.project_archive
    path = archive.export_project(str(tmp_path / "share.transbridge"), context)
    database = tmp_path / PROJECT_FILENAME
    with ZipFile(path) as package:
        manifest = package.read("manifest.json")
        database.write_bytes(package.read(PROJECT_FILENAME))
    with project_connection(database, write=True) as connection:
        settings = json.loads(connection.execute("SELECT settings FROM project").fetchone()[0])
        change(settings["remote_bindings"])
        connection.execute("UPDATE project SET settings = ?", (json.dumps(settings),))
    with ZipFile(path, "w") as package:
        package.writestr("manifest.json", manifest)
        package.write(database, PROJECT_FILENAME)
    with pytest.raises(UnsupportedProjectFormat) as rejected:
        archive.inspect_import(path, context)
    assert "private-key" not in str(rejected.value)
    with pytest.raises(UnsupportedProjectFormat):
        archive.import_project(path, context, requested_name="不可信副本", copy_on_identity_conflict=True)
    assert services.projects.read_snapshot(active.project_ref) == original
    assert len(services.project_catalog.list_projects().projects) == 1


def test_package_export_does_not_apply_options_to_a_different_project(bound_project, tmp_path):
    services, context = bound_project
    path = tmp_path / "existing.transbridge"
    path.write_bytes(b"existing")
    with pytest.raises(ProjectStorageConflict):
        services.project_archive.export_project(str(path), replace(context, project_id="other"), include_nexus=False)
    assert path.read_bytes() == b"existing"


def test_signed_source_reference_blocks_export_without_leaking_url_or_replacing_destination(bound_project, tmp_path):
    services, context = bound_project
    active = services.project_lifecycle.active
    store = services.projects.store_for(active.project_ref.identity)
    with project_connection(store.path, write=True) as connection:
        connection.execute("UPDATE source_reference SET path = ?", (r"https:\cdn.invalid\file?key=private",))
    path = tmp_path / "existing.transbridge"
    path.write_bytes(b"existing")
    with pytest.raises(UnsupportedProjectFormat) as rejected:
        services.project_archive.export_project(str(path), context, include_nexus=False)
    assert "private" not in str(rejected.value)
    assert path.read_bytes() == b"existing"


def test_local_source_reference_and_game_translation_are_not_scanned_for_secrets(bound_project, tmp_path):
    services, context = bound_project
    active = services.project_lifecycle.active
    store = services.projects.store_for(active.project_ref.identity)
    (entry,) = store.read_page(active.formal_variant_ref.identity)
    text = "请访问 https://example.invalid/guide 查看按键设置。"
    assert services.gui_project_commands.update_entry(entry.snapshot.entry_key, context, translation=text).is_success
    assert services.gui_project_commands.save(context).is_success
    reference = r"\\?\D:\Mod\key=开锁\Source.esp"
    with project_connection(store.path, write=True) as connection:
        connection.execute("UPDATE source_reference SET path = ?", (reference,))
    archive = services.project_archive
    path = archive.export_project(str(tmp_path / "local.transbridge"), context)
    copy = ProjectStore(
        archive.import_project(path, context, requested_name="本地副本", copy_on_identity_conflict=True)
    )
    assert copy.sources()[0].reference_path == reference
    assert copy.read_page(copy.summary().active_variant)[0].state.translation == text
