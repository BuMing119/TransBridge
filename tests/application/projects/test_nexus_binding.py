# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from dataclasses import replace

import pytest

from tests.application.projects import test_source_update_plugin
from tests.application.projects.test_lifecycle import _active, _context, _harness, _refs
from tests.application.projects.test_source_update_plugin import _create, _plugin
from transbridge.application.projects import ProjectSourceRequest
from transbridge.application.projects.nexus_binding import (
    NexusAdaptation,
    NexusBindingCommands,
    NexusProjectBinding,
    NexusTarget,
    NexusTrack,
    project_nexus_binding,
    reconcile_nexus_sources,
)
from transbridge.application.projects.remote_binding import ParaTranzProjectBinding, project_paratranz_binding

services = test_source_update_plugin.services
TARGET = NexusTarget(22, "mod-22", "translation", 7)
TARGETS = NexusProjectBinding(targets=(TARGET,))


def _saved(commands, binding, *, account_id=7):
    result = commands.save(binding, commands.capture(), account_id=account_id, verified_targets=binding.targets)
    assert result.is_success, result.diagnostics
    return result.value


def test_target_requires_matching_permission_and_exact_scope():
    active = _active(*_refs("first", "main"))
    harness = _harness(active, {})
    commands = NexusBindingCommands(harness.service, _context())
    scope = commands.capture()
    for options in (
        {"account_id": None},
        {"account_id": 7},
        {"account_id": 8, "verified_targets": (TARGET,)},
        {"account_id": 7, "verified_targets": (replace(TARGET, file_id="another"),)},
    ):
        denied = commands.save(TARGETS, scope, **options)
        assert denied.diagnostics[0].code == "NEXUS_TARGET_UNVERIFIED"
        assert "重新选择汉化页面" in denied.diagnostics[0].message
    for stale in (
        replace(scope, project_id="second"),
        replace(scope, generation=scope.generation + 1),
        replace(scope, project_revision=scope.project_revision + 1),
    ):
        result = commands.save(TARGETS, stale, account_id=7, verified_targets=(TARGET,))
        assert result.diagnostics[0].code == "NEXUS_PROJECT_STALE"
        assert "重新打开关联窗口" in result.diagnostics[0].message
    assert not harness.store.calls
    harness.store.fail_commit = True
    failed = commands.save(TARGETS, scope, account_id=7, verified_targets=(TARGET,))
    assert not failed.is_success
    assert harness.store.calls[-1][0] == "rollback"
    assert harness.service.active is active and commands.capture() == scope
    harness.store.fail_commit = False
    assert _saved(commands, TARGETS)["nexus_binding"] == TARGETS.to_dict()
    assert not commands.save(None, scope, account_id=7).is_success
    assert _saved(commands, TARGETS)["project_revision"] == 1
    assert harness.store.saved_revisions == [1]


def test_same_named_projects_do_not_share_targets_or_scopes():
    active = _active(*_refs("first", "main"))
    other = _active(*_refs("second", "main"))
    other.project.envelope.data["name"] = active.project.envelope.data["name"]
    first, second = _harness(active, {}), _harness(other, {})
    commands = NexusBindingCommands(first.service, _context())
    alternate = NexusBindingCommands(second.service, _context())
    selection = NexusProjectBinding(targets=(NexusTarget(33, "mod-33", "another-file", 7),))
    stale = commands.capture()
    _saved(commands, TARGETS)
    assert not alternate.save(TARGETS, stale, account_id=7, verified_targets=TARGETS.targets).is_success
    _saved(alternate, selection)
    assert project_nexus_binding(first.service.active.project) == TARGETS
    assert project_nexus_binding(second.service.active.project) == selection


def test_binding_and_adaptation_persist_independently_of_paratranz_and_variant(services, tmp_path):
    source = tmp_path / "main.esp"
    _plugin(source, [(0x800, "Hello")])
    request, path = _create(services, source)
    lifecycle = services.project_lifecycle
    commands = NexusBindingCommands(lifecycle, request)
    source_id = commands.sources()[0]["source_id"]
    detached = commands.sources()[0]
    detached["source_id"] = "bad-id"
    assert commands.sources()[0]["source_id"] == source_id
    ref = lifecycle.active.project_ref
    track = NexusTrack(11, "mod-11", "main", (source_id,))
    target = replace(TARGET, source_ids=(source_id,))
    patch = replace(target, scheme_id="alternate", file_id="optional")
    binding = NexusProjectBinding((track,), (target, patch))
    cloud = ParaTranzProjectBinding(42, "Cloud", "https://paratranz.cn")
    assert services.project_remote_bindings.set_paratranz_binding(cloud, request).is_success
    receipt = _saved(commands, binding)
    assert receipt["paratranz_binding"] == cloud.to_dict()
    assert receipt["nexus_binding"] == binding.to_dict()
    assert project_nexus_binding(services.projects.read_snapshot(ref)) == binding
    adaptation = NexusAdaptation(11, "mod-11", "main", "v123", "v1.7.3-rc", (source_id,))
    scope = commands.capture()
    assert not commands.confirm_adaptation(replace(adaptation, file_id="wrong"), scope).is_success
    assert commands.confirm_adaptation(adaptation, scope).is_success
    adapted = project_nexus_binding(lifecycle.active.project)
    (evidence,) = adapted.tracks[0].evidence
    assert evidence.version_id == "v123" and evidence.matches(commands.sources()[0])
    assert services.gui_project_commands.create_variant("译稿二", request, copy_active=True).is_success
    assert services.project_remote_bindings.clear_paratranz_binding(request).is_success
    assert services.current_project_opener.open_path(path, request).is_success
    assert project_nexus_binding(lifecycle.active.project) == adapted
    assert project_paratranz_binding(lifecycle.active.project) is None
    assert services.project_remote_bindings.set_paratranz_binding(cloud, request).is_success
    _saved(commands, replace(adapted, targets=()), account_id=None)
    stored = services.projects.read_snapshot(ref)
    assert project_nexus_binding(stored).tracks == adapted.tracks
    assert project_paratranz_binding(stored) == cloud
    assert commands.save(None, commands.capture(), account_id=None).is_success
    stored = services.projects.read_snapshot(ref)
    assert project_nexus_binding(stored) is None and project_paratranz_binding(stored) == cloud


def test_unsaved_and_unknown_sources_cannot_be_bound(services, tmp_path):
    source = tmp_path / "main.esp"
    _plugin(source, [(0x800, "Hello")])
    request, _ = _create(services, source)
    commands = NexusBindingCommands(services.project_lifecycle, request)
    patch = tmp_path / "patch.esp"
    _plugin(patch, [(0x802, "Patch")])
    added = services.gui_project_commands.add_source(ProjectSourceRequest(str(patch)), request)
    assert added.is_success
    track = NexusTrack(11, "mod-11", "patch", (added.value.source_id,))
    binding = NexusProjectBinding((track,))
    failed = commands.save(binding, commands.capture(), account_id=None)
    assert failed.diagnostics[0].code == "NEXUS_SOURCE_SAVE_REQUIRED"
    assert "先保存工程" in failed.diagnostics[0].message
    assert services.gui_project_commands.save(request).is_success
    orphan = NexusProjectBinding((replace(track, source_ids=("missing",)),))
    assert not commands.save(orphan, commands.capture(), account_id=None).is_success
    _saved(commands, binding, account_id=None)


@pytest.mark.parametrize("clear", [False, True])
def test_paratranz_commit_does_not_persist_pending_source_removal(services, tmp_path, clear):
    source = tmp_path / "main.esp"
    _plugin(source, [(0x800, "Hello")])
    request, _ = _create(services, source)
    lifecycle = services.project_lifecycle
    ref = lifecycle.active.project_ref
    commands = NexusBindingCommands(lifecycle, request)
    source_id = commands.sources()[0]["source_id"]
    binding = NexusProjectBinding((NexusTrack(11, "mod-11", "main", (source_id,)),))
    _saved(commands, binding, account_id=None)
    cloud = ParaTranzProjectBinding(42, "Cloud", "https://paratranz.cn")
    remote = services.project_remote_bindings
    if clear:
        assert remote.set_paratranz_binding(cloud, request).is_success
    assert services.gui_project_commands.remove_source(source_id, request).is_success
    assert lifecycle.active.project_dirty
    assert project_nexus_binding(lifecycle.active.project) is None
    result = remote.clear_paratranz_binding(request) if clear else remote.set_paratranz_binding(cloud, request)
    assert result.is_success, result.diagnostics
    persisted = services.projects.read_snapshot(ref)
    assert project_nexus_binding(persisted) == binding
    assert project_paratranz_binding(persisted) == (None if clear else cloud)
    assert services.gui_project_commands.save(request).is_success
    assert project_nexus_binding(services.projects.read_snapshot(ref)) is None


def test_unsupported_project_fields_and_invalid_file_mappings_are_rejected():
    track = NexusTrack(11, "mod-11", "main", ("s1", "s2"))
    with pytest.raises(ValueError, match="一次选齐对应的源文件"):
        NexusProjectBinding((track, track))
    with pytest.raises(ValueError):
        NexusProjectBinding((track,), (replace(TARGET, file_id=track.file_id),))
    with pytest.raises(ValueError):
        NexusProjectBinding(targets=(TARGET, replace(TARGET, file_id="different")))
    with pytest.raises(ValueError):
        replace(track, source_ids=("s1", "s1"))
    for key, value in (
        ("unexpected", "unexpected"),
        ("api_key", "test-token"),
        ("source_ids", ["s1", "s1"]),
        ("scheme_id", "https://example.test?key=test-token"),
        ("file_id", "sk-fake-public-test"),
        ("account_id", True),
        ("page_id", -1),
        ("mod_id", "https://example.test?expires=bad"),
        ("game_domain", "skyrim"),
    ):
        raw = TARGETS.to_dict()
        raw["targets"][0][key] = value
        with pytest.raises(ValueError):
            NexusProjectBinding.from_mapping(raw)


def test_reconcile_clears_whole_pack_on_one_changed_member_and_never_retargets_implicitly():
    ids = ("s1", "s2")
    sources = [{"source_id": key, "fingerprint": "a" * 64} for key in ids]
    track = NexusTrack(11, "mod-11", "main", ids)
    target = replace(TARGET, source_ids=ids)
    binding = NexusProjectBinding((track,), (target,))
    data = {"sources": sources, "remote_bindings": {"nexus": binding.to_dict()}}
    version = NexusAdaptation(11, "mod-11", "main", "v1", "0.9 beta_2", ids)
    with pytest.raises(ValueError):
        reconcile_nexus_sources(data, version, changed_source_ids=("s1",))
    saved = reconcile_nexus_sources(data, version, changed_source_ids=ids)
    adapted = NexusProjectBinding.from_mapping(saved["remote_bindings"]["nexus"], sources=sources)
    assert len(adapted.tracks[0].evidence) == 2
    forged = adapted.to_dict()
    forged["tracks"][0]["evidence"][1]["token"] = "fake"
    with pytest.raises(ValueError):
        NexusProjectBinding.from_mapping(forged)
    changed = [sources[0], {**sources[1], "fingerprint": "b" * 64}]
    with pytest.raises(ValueError, match="重新确认汉化对应的版本"):
        NexusProjectBinding.from_mapping(adapted.to_dict(), sources=changed)
    updated = reconcile_nexus_sources({**saved, "sources": changed})
    assert updated["remote_bindings"] == data["remote_bindings"]
    removed = reconcile_nexus_sources({**saved, "sources": sources[:1]})
    assert removed["remote_bindings"]["nexus"] == NexusProjectBinding((replace(track, source_ids=("s1",)),)).to_dict()
    assert "remote_bindings" not in reconcile_nexus_sources({**saved, "sources": []})
