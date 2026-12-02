from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from itertools import count
from threading import Event

import pytest

from tests.plugin_fixtures import write_plugin
from transbridge.application.contracts import ErrorCategory, RequestContext
from transbridge.application.io import FormatId
from transbridge.application.io.identity import ExternalEntryRef
from transbridge.application.projects import ProjectProvisioningRequest, ProjectSourceRequest
from transbridge.application.projects.variant_commands import EntryStatePatch
from transbridge.bootstrap.persistence import build_persistence_v2_services
from transbridge.paratranz.file_transport import UploadCancellation
from transbridge.persistence.project_store import source_reads
from transbridge.persistence.v2.deferred_variant_rows import DeferredVariantRows


@pytest.fixture
def project(tmp_path, request):
    first = write_plugin(
        tmp_path / "主体.esp",
        [
            (0x800 + index, f"Shared{index}" if index else "Shared", "Alice")
            for index in range(getattr(request, "param", 1))
        ],
    )
    second = write_plugin(tmp_path / "扩展.esp", [(0x800, "Shared", "Bob")])
    ids = count()

    def next_id():
        return f"upload-{next(ids)}"

    services = build_persistence_v2_services(
        tmp_path / "data", id_factory=next_id, timestamp_factory=lambda: "2026-10-23T00:00:00+00:00"
    )
    context = RequestContext("upload-test", run_id="upload")
    created = services.gui_project_commands.create_project(
        ProjectProvisioningRequest(
            "分类上传测试",
            source=ProjectSourceRequest(
                str(first), FormatId.PLUGIN_SSE, options=(("source_namespace", "source:plugin:main"),)
            ),
            additional_sources=(
                ProjectSourceRequest(
                    str(second), FormatId.PLUGIN_SSE, options=(("source_namespace", "source:plugin:expansion"),)
                ),
            ),
        ),
        context,
    )
    assert created.is_success, created.diagnostics
    service = services.gui_project_commands._categorized_uploads
    yield services, service, context, first, second
    services.close()


def _snapshot(project, *, endpoint="https://paratranz.cn/api", remote_project_id=42):
    _services, service, context, *_ = project
    result = service.snapshot(context, endpoint=endpoint, remote_project_id=remote_project_id)
    assert result.is_success, result.diagnostics
    return result.value


def test_snapshot_contains_all_registered_sources_and_authoritative_unsaved_translations(project):
    services, service, context, *_ = project
    original = _snapshot(project)
    source = original.sources[0]
    key = source.entries[0].identity
    assert services.gui_project_commands.update_entry(key, context, translation="尚未保存", stage=3).is_success
    assert services.project_lifecycle.active.dirty

    snapshot = _snapshot(project)

    assert {source.label for source in snapshot.sources} == {"主体.esp", "扩展.esp"}
    assert len({source.source_id for source in snapshot.sources}) == 2
    assert len({source.entries[0].identity for source in snapshot.sources}) == 2
    state = next(entry for source in snapshot.sources for entry in source.entries if entry.identity == key)
    assert (state.translation, state.stage) == ("尚未保存", 3)
    assert service.current(original, context).is_success


def test_snapshot_excludes_disabled_source_and_uses_source_id_after_rename(project):
    services, _service, context, *_ = project
    before = _snapshot(project)
    active = services.project_lifecycle.active
    data = dict(active.project.envelope.data)
    sources = [dict(source) for source in data["sources"]]
    first_id = before.sources[0].source_id
    for source in sources:
        if source["source_id"] == first_id:
            source["display_name"] = "新插件名.esp"
        else:
            source["enabled"] = False
    data["sources"] = sources
    updated = replace(active.project, envelope=replace(active.project.envelope, data=data, revision=1))
    assert services.project_lifecycle.commit_project_update(updated, 0, context).is_success

    snapshot = _snapshot(project)

    assert len(snapshot.sources) == 1
    assert (snapshot.sources[0].source_id, snapshot.sources[0].label) == (first_id, "新插件名.esp")


def test_changed_source_file_preserves_saved_upload_text_until_explicit_source_update(project):
    _services, service, context, first, _second = project
    write_plugin(first, [(0x800, "Shared", "Changed on disk")])

    result = service.snapshot(context, endpoint="https://paratranz.cn", remote_project_id=42)

    assert result.is_success, result.diagnostics
    assert {entry.original for source in result.value.sources for entry in source.entries} == {"Alice", "Bob"}


@pytest.mark.parametrize("change", ["project", "variant", "generation", "project_revision", "variant_revision"])
def test_frozen_upload_checks_identity_but_tolerates_local_revision_changes(project, change):
    _services, service, context, *_ = project
    snapshot = _snapshot(project)
    invalid = replace(
        snapshot,
        **{
            "project": {"project_id": "other"},
            "variant": {"variant_id": "other"},
            "generation": {"generation": snapshot.generation + 1},
            "project_revision": {"project_revision": snapshot.project_revision + 1},
            "variant_revision": {"variant_revision": snapshot.variant_revision + 1},
        }[change],
    )

    result = service.current(invalid, context)

    if change in {"project", "variant"}:
        assert not result.is_success
        assert result.diagnostics[0].code == "CATEGORIZED_UPLOAD_STALE"
    else:
        assert result.is_success


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"project_id": "other"}, "PROJECT_CONTEXT_MISMATCH"),
        ({"variant_id": "other"}, "VARIANT_CONTEXT_MISMATCH"),
    ],
)
def test_snapshot_rejects_another_local_project_or_variant_context(project, changes, code):
    _services, service, context, *_ = project
    result = service.snapshot(replace(context, **changes), endpoint="https://paratranz.cn", remote_project_id=42)
    assert not result.is_success
    assert result.diagnostics[0].code == code


def test_current_checks_identity_without_rehydrating_source_files(project):
    services, _service, context, first, second = project
    captured = _snapshot(project)
    first.unlink()
    second.unlink()

    result = services.gui_project_commands.categorized_upload_current(captured, context)

    assert result.is_success
    assert result.value is captured


@pytest.mark.parametrize("old_metadata", [None, "malformed", [{"endpoint": "https://paratranz.cn", "files": "broken"}]])
def test_malformed_historical_binding_metadata_is_not_read_or_rewritten(project, old_metadata):
    services, _service, context, *_ = project
    active = services.project_lifecycle.active
    data = dict(active.project.envelope.data)
    data["paratranz_categorized_uploads"] = old_metadata
    updated = replace(
        active.project,
        envelope=replace(active.project.envelope, data=data, revision=active.project.envelope.revision + 1),
    )
    assert services.project_lifecycle.commit_project_update(
        updated, active.project.envelope.revision, context
    ).is_success
    current = services.project_lifecycle.active
    before = (current.project, current.variant.snapshot(), services.project_lifecycle.generation, current.dirty)

    captured = services.gui_project_commands.categorized_upload_snapshot(
        context, endpoint="https://paratranz.cn/api", remote_project_id=42
    )

    assert captured.is_success, captured.diagnostics
    assert len(captured.value.sources) == 2
    after = services.project_lifecycle.active
    assert (after.project, after.variant.snapshot(), services.project_lifecycle.generation, after.dirty) == before
    assert after.project.envelope.data["paratranz_categorized_uploads"] == old_metadata


def test_source_snapshot_omits_remote_references_without_changing_local_state_or_saving(project):
    services, service, context, *_ = project
    original = _snapshot(project)
    key = original.sources[0].entries[0].identity
    reference = ExternalEntryRef("paratranz", "project:42", 101, (("endpoint", "malformed"), ("file_id", 11)))
    assert services.gui_project_commands.replace_entry_records(
        {key: EntryStatePatch("未保存译文", 3, (reference,))}, context
    ).is_success
    active = services.project_lifecycle.active
    before = (active.project, active.variant.snapshot(), services.project_lifecycle.generation, active.dirty)
    disk_project = services.projects.read_snapshot(active.project_ref)
    disk_variant = services.variants.read_snapshot(active.formal_variant_ref)

    captured = _snapshot(project)

    assert all(not entry.external_refs for source in captured.sources for entry in source.entries)
    state = next(entry for entry in active.variant.snapshot().entries if entry.entry_key == key)
    assert state.external_refs == (reference,)
    assert state.translation == "未保存译文"
    assert (active.project, active.variant.snapshot(), services.project_lifecycle.generation, active.dirty) == before
    assert services.projects.read_snapshot(active.project_ref) == disk_project
    assert services.variants.read_snapshot(active.formal_variant_ref) == disk_variant
    assert service.current(captured, context).is_success


def test_source_update_and_reopen_preserve_stable_source_identity_without_upload_bindings(project):
    services, _service, context, first, _second = project
    original = _snapshot(project)
    source = next(source for source in original.sources if source.label == first.name)
    active = services.project_lifecycle.active
    project_path = services.projects.path_for(active.project_ref)
    replacement = first.with_name("新版主体.esp")
    replacement.write_bytes(first.read_bytes())
    prepared = services.project_source_updates.prepare(project_path, source.source_id, str(replacement), context)
    assert prepared.is_success, prepared.diagnostics
    updated = services.project_source_updates.commit(prepared.value.token, context)
    assert updated.is_success, updated.diagnostics
    reopened = services.current_project_opener.open_path(project_path, context)
    assert reopened.is_success, reopened.diagnostics

    captured = _snapshot(project)

    renamed = next(item for item in captured.sources if item.source_id == source.source_id)
    assert renamed.label == replacement.name
    assert renamed.entries[0].identity == source.entries[0].identity
    assert "paratranz_categorized_uploads" not in services.project_lifecycle.active.project.envelope.data


@pytest.mark.parametrize("project_id", [0, -1, True])
def test_source_snapshot_rejects_invalid_remote_target(project, project_id):
    _services, service, context, *_ = project
    result = service.snapshot(context, endpoint="https://paratranz.cn", remote_project_id=project_id)
    assert not result.is_success


def _open_paged(services, project_path, context):
    prepared = services.current_project_opener.prepare_path(project_path, context, paged=True)
    assert prepared.is_success, prepared.diagnostics
    activated = services.current_project_opener.activate(prepared.value, context)
    assert activated.is_success, activated.diagnostics


def test_scoped_snapshot_reads_only_selected_sources_via_deferred_for_sources(project, monkeypatch):
    services, service, context, first, _second = project
    project_path = services.projects.path_for(services.project_lifecycle.active.project_ref)
    _open_paged(services, project_path, context)
    catalog = service.catalog(context).value
    first_item = next(item for item in catalog if item.label == first.name)

    observed_for_sources = []
    orig_for_sources = DeferredVariantRows.for_sources

    def spy_for_sources(self, namespaces):
        observed_for_sources.append(set(namespaces))
        return orig_for_sources(self, namespaces)

    monkeypatch.setattr(DeferredVariantRows, "for_sources", spy_for_sources)
    monkeypatch.setattr(
        DeferredVariantRows, "__iter__", lambda _self: pytest.fail("Scoped snapshot should not iterate all rows")
    )

    result = service.snapshot(
        context, endpoint="https://paratranz.cn/api", remote_project_id=42, source_ids=(first_item.source_id,)
    )
    assert result.is_success, result.diagnostics
    assert observed_for_sources == [{first_item.namespace}]
    assert tuple(source.source_id for source in result.value.sources) == (first_item.source_id,)
    assert len(result.value.source_names) == 2


def test_stored_source_reads_caches_unchanged_db_and_respects_cancellation(project, monkeypatch):
    services, service, context, first, _second = project
    variant = services.project_lifecycle.active.variant.snapshot()
    first_ns = next(item.namespace for item in service.catalog(context).value if item.label == first.name)

    before_upgrade = service._stored_sources.source(variant, first_ns)
    rich = service._stored_sources.source(variant, first_ns, include_dialogue_order=True)
    assert rich.dialogue_order is not None
    assert rich.entries == before_upgrade.entries
    assert len(service._stored_sources._cache) == 1

    monkeypatch.setattr(
        source_reads,
        "iter_source_read_entries",
        lambda *_args, **_kwargs: pytest.fail("Should reuse cached source hydration"),
    )
    assert service._stored_sources.source(variant, first_ns, include_dialogue_order=True) is rich
    plain = service._stored_sources.source(variant, first_ns, include_dialogue_order=False)
    assert plain.entries is rich.entries
    assert plain.dialogue_order is None

    cancelled = Event()
    cancelled.set()
    with pytest.raises(Exception) as exc_info:
        service._stored_sources.source(
            variant, first_ns, include_dialogue_order=True, cancellation=UploadCancellation(cancelled)
        )
    assert exc_info.value.category is ErrorCategory.CANCELLED

    monkeypatch.undo()
    key = rich.entries[0].entry_key
    assert services.gui_project_commands.update_entry(key, context, translation="新译文", stage=3).is_success
    saved = services.gui_project_commands.save(context)
    assert saved.is_success, saved.diagnostics

    read_calls = []
    orig_iter = source_reads.iter_source_read_entries

    def spy_iter(connection, namespace):
        read_calls.append(namespace)
        return orig_iter(connection, namespace)

    monkeypatch.setattr(source_reads, "iter_source_read_entries", spy_iter)
    refreshed = service._stored_sources.source(
        services.project_lifecycle.active.variant.snapshot(), first_ns, include_dialogue_order=True
    )
    assert read_calls == [first_ns]
    assert refreshed == rich


@pytest.mark.parametrize("project", [1500], indirect=True)
def test_stored_source_reads_release_previous_db_generations_after_saves(project):
    services, service, context, first, _second = project
    first_ns = next(item.namespace for item in service.catalog(context).value if item.label == first.name)
    stored = service._stored_sources
    hydration = stored.source(services.project_lifecycle.active.variant.snapshot(), first_ns)
    key = hydration.entries[0].entry_key
    assert len(hydration.entries) == 1500

    for index in range(6):
        edited = services.gui_project_commands.update_entry(key, context, translation=f"第 {index + 1} 版", stage=3)
        assert edited.is_success, edited.diagnostics
        saved = services.gui_project_commands.save(context)
        assert saved.is_success, saved.diagnostics
        variant = services.project_lifecycle.active.variant.snapshot()

        updated = stored.source(variant, first_ns)

        assert updated is not hydration
        assert len(updated.entries) == 1500
        assert len(stored._cache) == 1
        assert stored.source(variant, first_ns) is updated
        hydration = updated


def test_stored_source_reads_do_not_replace_new_cache_with_late_old_read(project, monkeypatch):
    services, service, context, first, _second = project
    first_ns = next(item.namespace for item in service.catalog(context).value if item.label == first.name)
    stored = service._stored_sources
    old_variant = services.project_lifecycle.active.variant.snapshot()
    before = stored.source(old_variant, first_ns)
    decoding = Event()
    resume = Event()
    original = source_reads.dialogue_order_from_snapshot

    def pause_first_decode(snapshot, **kwargs):
        if not decoding.is_set():
            decoding.set()
            assert resume.wait(10)
        return original(snapshot, **kwargs)

    monkeypatch.setattr(source_reads, "dialogue_order_from_snapshot", pause_first_decode)
    with ThreadPoolExecutor(max_workers=1) as executor:
        old_read = executor.submit(stored.source, old_variant, first_ns, include_dialogue_order=True)
        try:
            assert decoding.wait(10)
            edited = services.gui_project_commands.update_entry(
                before.entries[0].entry_key, context, translation="新译文", stage=3
            )
            assert edited.is_success, edited.diagnostics
            saved = services.gui_project_commands.save(context)
            assert saved.is_success, saved.diagnostics
            new_variant = services.project_lifecycle.active.variant.snapshot()
            current = stored.source(new_variant, first_ns, include_dialogue_order=True)
        finally:
            resume.set()
        assert old_read.result(timeout=10) is not current

    assert len(stored._cache) == 1
    assert stored.source(new_variant, first_ns, include_dialogue_order=True) is current
    assert stored.source(new_variant, first_ns).entries is current.entries


@pytest.mark.parametrize("project", [4], indirect=True)
@pytest.mark.parametrize(("limit", "capacity"), [("_CACHE_LIMIT", 1), ("_CACHE_ROW_LIMIT", 4)])
def test_stored_source_reads_evict_oldest_at_either_cache_limit(project, monkeypatch, limit, capacity):
    services, service, context, first, second = project
    variant = services.project_lifecycle.active.variant.snapshot()
    catalog = {item.label: item.namespace for item in service.catalog(context).value}
    stored = service._stored_sources
    monkeypatch.setattr(source_reads, limit, capacity)

    first_read = stored.source(variant, catalog[first.name])
    second_read = stored.source(variant, catalog[second.name])

    assert len(first_read.entries) == 4
    assert len(second_read.entries) == 1
    assert stored.source(variant, catalog[second.name]) is second_read
    assert stored.source(variant, catalog[first.name]) is not first_read
    assert stored.source(variant, catalog[second.name]) is not second_read


@pytest.mark.parametrize("project", [4], indirect=True)
def test_stored_source_reads_oversized_sources_without_evicting_cached_sources(project, monkeypatch):
    services, service, context, first, second = project
    variant = services.project_lifecycle.active.variant.snapshot()
    catalog = {item.label: item.namespace for item in service.catalog(context).value}
    stored = service._stored_sources
    monkeypatch.setattr(source_reads, "_CACHE_ROW_LIMIT", 3)

    small = stored.source(variant, catalog[second.name])
    large = stored.source(variant, catalog[first.name])
    reread = stored.source(variant, catalog[first.name])

    assert len(large.entries) == 4
    assert reread == large
    assert reread is not large
    assert stored.source(variant, catalog[second.name]) is small


def test_catalog_counts_use_sql_aggregation_with_unsaved_edit_and_tombstone_overlay(project, monkeypatch):
    services, service, context, first, second = project
    project_path = services.projects.path_for(services.project_lifecycle.active.project_ref)
    _open_paged(services, project_path, context)
    monkeypatch.setattr(
        DeferredVariantRows, "__iter__", lambda _self: pytest.fail("Catalog should not scan deferred entries")
    )

    catalog = {item.label: item for item in service.catalog(context).value}
    assert (catalog[first.name].count, catalog[second.name].count) == (1, 1)

    first_ns = catalog[first.name].namespace
    first_entries = tuple(services.project_lifecycle.active.variant.snapshot().entries.for_sources((first_ns,)))
    assert services.gui_project_commands.update_entry(
        first_entries[0].entry_key, context, translation="未保存", stage=2
    ).is_success
    updated_catalog = {item.label: item for item in service.catalog(context).value}
    assert (updated_catalog[first.name].count, updated_catalog[second.name].count) == (1, 1)

    patched_snapshot = replace(
        services.project_lifecycle.active.variant.snapshot(),
        entries=services.project_lifecycle.active.variant.snapshot().entries.patched((
            replace(first_entries[0], tombstone=True),
        )),
    )
    counts = service._stored_sources.namespace_counts(patched_snapshot)
    assert first_ns not in counts
    assert counts[catalog[second.name].namespace] == 1
