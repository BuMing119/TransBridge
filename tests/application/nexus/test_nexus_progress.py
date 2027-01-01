from dataclasses import replace

import pytest

from tests.application.projects import test_source_update_plugin
from tests.application.projects.test_source_update_plugin import _create, _plugin
from transbridge.application.io import Stage
from transbridge.application.nexus.checks import NexusChecks
from transbridge.application.nexus.contracts import FileVersion, ModFile, ModPage, NexusAccount, NexusError, Selection
from transbridge.application.nexus.journal import ReleaseIntent, ReleaseRecord, ReleaseStep
from transbridge.application.nexus.observations import Observation
from transbridge.application.nexus.progress import mappings, matching_release, publication_progress
from transbridge.application.nexus.release_plan import ReleaseArchive, ReleaseMetadata, ReleasePlan, ReleaseScope
from transbridge.application.nexus.update_check import ChainStatus
from transbridge.application.projects.nexus_binding import (
    NexusAdaptation,
    NexusBindingCommands,
    NexusProjectBinding,
    NexusTarget,
    NexusTrack,
)
from transbridge.application.terminology_profiles import ProfileTermMapping, TerminologyProfileContent
from transbridge.application.terminology_profiles.service import TerminologyProfileService
from transbridge.persistence.nexus.check_cache import CheckCache
from transbridge.persistence.project_store.repository import ProjectStore
from transbridge.persistence.terminology.repository import SqliteTerminologyRepository

services = test_source_update_plugin.services
ORIGINAL = FileVersion("orig", "upstream-1", "1.7.3", "1")
LOCALIZED = FileVersion("local", "zh-1", "1.7.3-r2", "1")


class Remote:
    def __init__(self):
        self.data = {"orig": (ORIGINAL,), "local": (LOCALIZED,)}

    def lookup(self, page_id, *, verify_owner):
        return ModPage(page_id, f"page-{page_id}", "原版页面" if page_id == 1 else "简体中文")

    def files(self, mod_id):
        if mod_id == "page-1":
            return (ModFile(mod_id, "orig", "主文件"),)
        return (ModFile(mod_id, "local", "汉化补丁"),)

    def versions(self, file_id):
        return self.data[file_id]


class Journal:
    def __init__(self, record):
        self.record = record
        self.project_id = record.intent.plan().scope.project_id

    def list_records(self, account_id, *, project_id):
        assert account_id == 7 and project_id == self.project_id
        return (self.record,)


def _record(project, evidence):
    source_id, _ = project.sources[0]
    request = ReleasePlan(
        NexusAccount(7, "User"),
        Selection(ModPage(2, "page-2", "同名"), ModFile("page-2", "local", "同名")),
        ReleaseArchive("中文.zip", 10, "a" * 64, ("Test.esp",)),
        ReleaseMetadata("Local", "1.7.3-r2"),
        ReleaseScope(
            project_id=project.project_id,
            translation_version=project.variant_id,
            source_ids=(source_id,),
            source_evidence=evidence,
            adapted_versions=((source_id, "upstream-1"),),
        ),
    )
    return ReleaseRecord(
        "id",
        "run",
        ReleaseIntent.from_plan(request),
        (ReleaseStep("file", "done", 1),),
        1,
        1,
        file_id="local",
        version_id="zh-1",
    )


@pytest.fixture
def bound(services, tmp_path):
    path = tmp_path / "Test.esp"
    _plugin(path, [(0x800, "Hello")])
    request, _ = _create(services, path)
    commands = NexusBindingCommands(services.project_lifecycle, request)
    source_id = commands.sources()[0]["source_id"]
    target = NexusTarget(2, "page-2", "local", 7, (source_id,))
    binding = NexusProjectBinding((NexusTrack(1, "page-1", "orig", (source_id,)),), (target,))
    assert commands.save(binding, commands.capture(), account_id=7, verified_targets=(target,)).is_success
    adaptation = NexusAdaptation(1, "page-1", "orig", "upstream-1", "1.7.3", (source_id,))
    assert commands.confirm_adaptation(adaptation, commands.capture()).is_success
    catalog = services.project_catalog
    project = catalog.nexus_project(commands.capture().project_id)
    evidence = catalog.nexus_source_evidence(project.project_id, project.variant_id, (source_id,))
    remote = Remote()
    journal = Journal(_record(project, evidence))
    checker = NexusChecks(catalog, remote, CheckCache(tmp_path / "check.sqlite3"), journal, 7)
    return checker, project, journal, remote, request, commands, adaptation


def _one(checker):
    result = checker.run()
    assert not result.errors
    (row,) = result.rows
    assert not row.error
    return row


def test_real_catalog_check_is_read_only_and_compares_only_selected_translations(services, bound):
    checker, project, _, _, request, commands, _ = bound
    capture = commands.capture()
    active = services.project_lifecycle.active
    row = _one(checker)
    assert (row.original_name, row.original_page_name) == ("主文件", "原版页面")
    assert (row.target_name, row.target_page_name) == ("汉化补丁", "简体中文")
    (cached,) = checker.run(refresh=False).rows
    assert cached == replace(row, cached=True)
    assert (row.adapted_version, row.published_version, row.release_status) == ("1.7.3", "1.7.3-r2", "已同步")
    assert commands.capture() == capture
    assert services.project_lifecycle.active is active
    assert services.projects.read_snapshot(active.project_ref).envelope.revision == capture.project_revision
    assert services.project_management.rename("新工程名", request).is_success
    assert _one(checker).release_status == "已同步"
    entry = services.project_lifecycle.active.variant.snapshot().entries[0]
    assert services.gui_project_commands.update_entry(entry.entry_key, request, translation="你好").is_success
    assert services.gui_project_commands.save(request).is_success
    assert _one(checker).release_status == "待发布"
    with pytest.raises(NexusError):
        services.project_catalog.nexus_source_evidence(
            project.project_id, project.variant_id, row.source_ids, expected_revision=capture.project_revision
        )


def test_counts_match_saved_start_page_variant_without_hydrating_entries(services, bound, monkeypatch):
    checker, _, _, _, request, commands, _ = bound
    gui = services.gui_project_commands
    assert gui.create_variant("校对稿", request, copy_active=True).is_success
    entry = services.project_lifecycle.active.variant.snapshot().entries[0]
    assert gui.update_entry(entry.entry_key, request, translation="你好", stage=Stage.CHECKED.value).is_success
    assert gui.save(request).is_success
    (overview,) = services.project_catalog.list_project_overviews().projects
    active = services.project_lifecycle.active
    scope = commands.capture()

    def forbidden(*args, **kwargs):
        pytest.fail("A directory check must not open the project or load its translation rows")

    monkeypatch.setattr(services.projects, "candidate", forbidden)
    monkeypatch.setattr(ProjectStore, "read_page", forbidden)
    monkeypatch.setattr(ProjectStore, "iter_entries", forbidden)
    row = _one(checker)
    assert row.variant_name == "校对稿"
    assert row.source_names == ("Test.esp",)
    assert (
        (row.translated, row.total, row.questionable, row.proofread)
        == (overview.translated, overview.total, overview.questionable, overview.proofread)
        == (1, 1, 0, 1)
    )
    assert commands.capture() == scope
    assert services.project_lifecycle.active is active


def test_new_source_and_verified_release_move_independently(services, bound):
    checker, project, journal, remote, _, commands, adaptation = bound
    remote.data["orig"] += (FileVersion("orig", "upstream-2", "1.8", "2"),)
    row = _one(checker)
    assert (row.update_status, row.release_status) == ("有更新", "已发布")
    next_source = replace(adaptation, version_id="upstream-2", version="1.8")
    assert commands.confirm_adaptation(next_source, commands.capture()).is_success
    row = _one(checker)
    assert (row.update_status, row.release_status) == ("已适配", "待发布")
    record = journal.record
    scope = record.intent.plan().scope
    evidence = services.project_catalog.nexus_source_evidence(project.project_id, project.variant_id, scope.source_ids)
    updated = replace(scope, source_evidence=evidence, adapted_versions=((scope.source_ids[0], "upstream-2"),))
    new_plan = replace(record.intent.plan(), scope=updated, metadata=ReleaseMetadata("Local", "1.8-r1"))
    journal.record = replace(record, intent=ReleaseIntent.from_plan(new_plan), version_id="zh-2")
    remote.data["local"] += (FileVersion("local", "zh-2", "1.8-r1", "2"),)
    assert _one(checker).release_status == "已同步"
    remote.data["local"] += (FileVersion("local", "external", "1.8-r2", "3"),)
    assert _one(checker).release_status == "待核实"


def test_wrong_owner_scope_and_unknown_outcomes_never_imply_synchronization(bound):
    checker, _, journal, _, _, _, _ = bound
    record = journal.record
    journal.record = replace(record, steps=(ReleaseStep("file", "unknown", 1),))
    assert _one(checker).release_status == "待核实"
    plan = record.intent.plan()
    journal.record = replace(
        record, intent=ReleaseIntent.from_plan(replace(plan, scope=replace(plan.scope, adapted_versions=())))
    )
    assert _one(checker).release_status == "待核实"
    for wrong in (
        replace(plan, account=NexusAccount(3, "User")),
        replace(plan, scope=replace(plan.scope, translation_version="other")),
        replace(plan, scope=replace(plan.scope, scheme_id="different")),
        replace(plan, scope=ReleaseScope()),
    ):
        journal.record = replace(record, intent=ReleaseIntent.from_plan(wrong))
        assert _one(checker).release_status == "待发布"


def test_slow_remote_read_never_reports_sync_after_concurrent_edit(services, bound):
    checker, _, _, remote, request, _, _ = bound
    entry = services.project_lifecycle.active.variant.snapshot().entries[0]

    def versions(file_id):
        if file_id == "local":
            assert services.gui_project_commands.update_entry(entry.entry_key, request, translation="新译文").is_success
            assert services.gui_project_commands.save(request).is_success
        return remote.data[file_id]

    remote.versions = versions
    (row,) = checker.run().rows
    assert row.release_status == "待核实" and row.error
    assert row.translated is None and row.total is None


def test_each_scheme_uses_its_own_file_scope_and_published_revision(bound):
    _, project, journal, _, _, _, _ = bound
    original = project.binding.targets[0]
    target = replace(original, scheme_id="alternate")
    other = replace(original, scheme_id="secondary", file_id="local-2")
    project = replace(
        project,
        binding=replace(project.binding, targets=(target, other)),
        scheme_revisions=(("alternate", "1"), ("secondary", "2")),
    )
    primary, secondary = mappings(project)
    record = journal.record
    plan = record.intent.plan()
    scope = replace(plan.scope, scheme_id="alternate", scheme_revision="1")
    record = replace(record, intent=ReleaseIntent.from_plan(replace(plan, scope=scope)))
    assert matching_release(project, primary, (record,)) is record
    assert not matching_release(project, secondary, (record,))

    def status(project):
        return publication_progress(
            project,
            primary,
            ChainStatus("已适配", ORIGINAL),
            account_id=7,
            record=record,
            evidence=scope.source_evidence,
            remote=Observation((LOCALIZED,), 100),
        ).status

    assert status(project) == "已同步"
    assert status(replace(project, scheme_revisions=(("alternate", "2"),))) == "待发布"
    assert status(replace(project, scheme_revisions=())) == "待核实"


def test_bound_scheme_shows_saved_name_instead_of_profile_id(services, bound):
    checker, project, _, _, _, commands, _ = bound
    store = SqliteTerminologyRepository.open(services.projects.root, project.project_id)
    try:
        profiles = TerminologyProfileService(store.localization_profiles)
        content = TerminologyProfileContent((ProfileTermMapping("Sword", "剑"),))
        profile = profiles.create_with_content(project.project_id, "简体译名", content)
        profiles.publish(profile.profile_id, expected_draft_revision=0)
    finally:
        store.close()
    target = replace(project.binding.targets[0], scheme_id=profile.profile_id)
    binding = replace(project.binding, targets=(target,))
    assert commands.save(binding, commands.capture(), account_id=7, verified_targets=(target,)).is_success
    row = _one(checker)
    assert row.scheme_name == "简体译名"
    assert row.target.scheme_id == profile.profile_id
