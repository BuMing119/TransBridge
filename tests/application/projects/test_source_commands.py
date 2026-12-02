from dataclasses import replace

import pytest

from transbridge.application.contracts import OperationResult, RequestContext
from transbridge.application.io import FormatId, SourceDescriptor, SourceSnapshot
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.application.projects.models import ActiveProject
from transbridge.application.projects.provisioning import (
    PreparedProjectSource,
    PreparedSourceHydration,
    ProjectSourceRequest,
)
from transbridge.application.projects.source_commands import (
    ProjectSourceMutationService,
    source_request_with_initial_entry_states,
)
from transbridge.config.text_encoding import TextEncodings
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.persistence.v2 import (
    ProjectDto,
    ProjectId,
    ProjectRef,
    SchemaEnvelope,
    SourceBaseline,
    SourceFingerprint,
    VariantAggregate,
    VariantEntryState,
    VariantId,
    VariantRef,
    VariantSnapshot,
)
from transbridge.persistence.v2.baselines import BaselineRegistry


class _Lifecycle:
    def __init__(self, active: ActiveProject) -> None:
        self.active = active

    def commit_active_content(
        self,
        project,
        variant,
        context,
        *,
        expected_project_revision,
        expected_variant_revision,
        before_publish,
        source_additions=(),
        source_removals=(),
    ):
        if self.active.project.envelope.revision != expected_project_revision:
            return OperationResult.failed(ValueError("stale project"), run_id=context.run_id)
        assert self.active.variant is not None
        if self.active.variant.revision != expected_variant_revision:
            return OperationResult.failed(ValueError("stale variant"), run_id=context.run_id)
        before_publish()
        self.active = replace(self.active, project=project, variant=VariantAggregate(variant))
        return OperationResult.completed(self.active.summary(), run_id=context.run_id)


class _Preparer:
    def __init__(self, prepared: PreparedProjectSource) -> None:
        self.prepared = prepared
        self.last_request = None

    def prepare_source(self, request, context, *, role, common_options):
        assert role == "primary"
        assert request.location == self.prepared.to_dict()["location"]
        self.last_request = request
        return self.prepared


def _hydrate_fixture(descriptor, baseline):
    location = descriptor["location"]
    fingerprint = baseline.fingerprint.sha256
    read_options = TextEncodings().read_options()
    snapshot = SourceSnapshot(
        SourceDescriptor(location),
        FormatId.PLUGIN_SSE,
        fingerprint,
        0,
        lease_id="test-input",
        encoding=read_options["input_encoding"],
        metadata=tuple((key, read_options[key]) for key in ("source_language", "text_read_policy")),
    )
    entries = tuple(
        TranslationEntry(
            state.entry_key.local_key,
            state.entry_key.local_key,
            "Original",
            state.translation,
            state.stage.value,
            "NPC_:FULL",
            entry_key=state.entry_key,
        ).snapshot()
        for state in baseline.entries
    )
    return PreparedProjectSource(
        tuple(descriptor.items()),
        baseline,
        hydration=PreparedSourceHydration(location, fingerprint, FormatId.PLUGIN_SSE, snapshot, entries),
    )


def _setup(*, variant_count: int = 1):
    project_ref = ProjectRef(ProjectId("project"))
    variant_ref = VariantRef(VariantId("variant"), project_ref.identity)
    variant_refs = (variant_ref,) + tuple(
        VariantRef(VariantId(f"variant-{index}"), project_ref.identity) for index in range(2, variant_count + 1)
    )
    project = ProjectDto(
        SchemaEnvelope(
            3,
            project_ref.kind,
            project_ref.identity.value,
            0,
            {
                "name": "Project",
                "sources": [],
                "source_relations": [],
                "source_registry_diagnostics": [],
                "variant_ids": [item.identity.value for item in variant_refs],
                "active_variant_id": variant_ref.identity.value,
            },
        )
    )
    aggregate = VariantAggregate(VariantSnapshot(variant_ref, (), ()))
    active = ActiveProject(project, aggregate, variant_ref, 0, 0)
    namespace = SourceNamespace("source:plugin:test")
    baseline = SourceBaseline(
        SourceFingerprint(namespace, "a" * 64),
        (VariantEntryState(EntryKey(namespace, "entry"), "译文", 1),),
    )
    prepared = _hydrate_fixture(
        {
            "source_id": namespace.value,
            "enabled": True,
            "format_id": FormatId.PLUGIN_SSE.value,
            "location": "D:/fixtures/plugin.esp",
            "fingerprint": "a" * 64,
            "role": "primary",
        },
        baseline,
    )
    registry = BaselineRegistry()
    for item in variant_refs:
        registry.register(project_ref, item, (), allow_empty=True)
    lifecycle = _Lifecycle(active)
    service = ProjectSourceMutationService(lifecycle, registry, _Preparer(prepared))
    context = RequestContext("ui", "run", project_ref.identity.value, variant_ref.identity.value)
    return service, lifecycle, registry, project_ref, variant_ref, context


def test_add_and_remove_source_update_project_variant_and_baseline_together() -> None:
    service, lifecycle, registry, project_ref, variant_ref, context = _setup()

    added = service.add_source(
        ProjectSourceRequest("D:/fixtures/plugin.esp", FormatId.PLUGIN_SSE),
        context,
    )

    assert added.is_success
    assert lifecycle.active.project.envelope.revision == 1
    assert lifecycle.active.variant is not None
    added_snapshot = lifecycle.active.variant.snapshot()
    assert added_snapshot.revision == 1
    assert [entry.translation for entry in added_snapshot.entries] == ["译文"]
    assert len(lifecycle.active.project.envelope.data["sources"]) == 1
    assert len(registry.provide(lifecycle.active.project, variant_ref, context)) == 1

    removed = service.remove_source(added.value.source_id, context)

    assert removed.is_success
    assert lifecycle.active.project.envelope.revision == 2
    assert lifecycle.active.variant is not None
    removed_snapshot = lifecycle.active.variant.snapshot()
    assert removed_snapshot.revision == 2
    assert removed_snapshot.entries == ()
    assert lifecycle.active.project.envelope.data["sources"] == []
    assert registry.provide(lifecycle.active.project, variant_ref, context) == ()


def test_duplicate_source_is_rejected_without_partial_state() -> None:
    service, lifecycle, registry, _project_ref, variant_ref, context = _setup()
    assert service.add_source(ProjectSourceRequest("D:/fixtures/plugin.esp", FormatId.PLUGIN_SSE), context).is_success
    before_project = lifecycle.active.project
    assert lifecycle.active.variant is not None
    before_variant = lifecycle.active.variant.snapshot()

    duplicate = service.add_source(ProjectSourceRequest("D:/fixtures/plugin.esp", FormatId.PLUGIN_SSE), context)

    assert not duplicate.is_success
    assert lifecycle.active.project == before_project
    assert lifecycle.active.variant is not None and lifecycle.active.variant.snapshot() == before_variant
    assert len(registry.provide(lifecycle.active.project, variant_ref, context)) == 1


def test_new_registration_identity_depends_on_content_namespace_instead_of_reference() -> None:
    first, *_first_context, first_context = _setup()
    second, *_second_context, second_context = _setup()
    original = second._preparer.prepared
    descriptor = original.to_dict()
    descriptor["location"] = "D:/other/reference.esp"
    second._preparer.prepared = _hydrate_fixture(descriptor, original.baseline)

    first_result = first.add_source(ProjectSourceRequest("D:/fixtures/plugin.esp", FormatId.PLUGIN_SSE), first_context)
    second_result = second.add_source(
        ProjectSourceRequest("D:/other/reference.esp", FormatId.PLUGIN_SSE), second_context
    )

    assert first_result.is_success and second_result.is_success
    assert first_result.value.source_id == second_result.value.source_id


@pytest.mark.parametrize("location", ["D:/fixtures/plugin.esp", "D:/other/PLUGIN.ESP"])
def test_same_basename_with_new_content_preserves_existing_registration(location) -> None:
    service, lifecycle, registry, _project, variant, context = _setup()
    request = ProjectSourceRequest("D:/fixtures/plugin.esp", FormatId.PLUGIN_SSE)
    assert service.add_source(request, context).is_success
    lifecycle.active.project.envelope.data["sources"][0]["source_id"] = "existing-saved-id"
    original = service._preparer.prepared
    namespace = SourceNamespace("source:replacement")
    descriptor = original.to_dict()
    descriptor["source_id"] = namespace.value
    descriptor["fingerprint"] = "b" * 64
    descriptor["location"] = location
    baseline = SourceBaseline(
        SourceFingerprint(namespace, "b" * 64), (VariantEntryState(EntryKey(namespace, "other"), "另一译文", 1),)
    )
    service._preparer.prepared = _hydrate_fixture(descriptor, baseline)

    before_project = lifecycle.active.project
    before_variant = lifecycle.active.variant.snapshot()
    added = service.add_source(ProjectSourceRequest(location, FormatId.PLUGIN_SSE), context)

    assert not added.is_success
    assert added.diagnostics[0].code == "PROJECT_SOURCE_NAME_DUPLICATE"
    assert "更新源文件" in added.diagnostics[0].message
    assert lifecycle.active.project == before_project
    assert lifecycle.active.variant.snapshot() == before_variant
    assert len(registry.provide(lifecycle.active.project, variant, context)) == 1


def test_add_source_applies_initial_import_states_in_the_same_authoritative_commit() -> None:
    service, lifecycle, _registry, _project_ref, _variant_ref, context = _setup()
    request = source_request_with_initial_entry_states(
        ProjectSourceRequest("D:/fixtures/plugin.esp", FormatId.PLUGIN_SSE),
        {"entry": ("导入译文", 3)},
    )

    added = service.add_source(request, context)

    assert added.is_success
    assert lifecycle.active.variant is not None
    entry = lifecycle.active.variant.snapshot().entries[0]
    assert (entry.translation, entry.stage.value, entry.revision.value) == ("导入译文", 3, 1)
    assert dict(service._preparer.last_request.options) == TextEncodings().read_options()


@pytest.mark.parametrize("key_mode", ["qualified", "legacy", "bare", "wrong_original", "wrong_namespace"])
def test_real_duplicate_plugin_initial_states_require_complete_original_identity(tmp_path, key_mode) -> None:
    from tests.plugin_fixtures import write_plugin
    from transbridge.persistence.project_provisioning import TranslationIoProjectSourcePreparer

    service, lifecycle, _registry, _project_ref, _variant_ref, context = _setup()
    path = write_plugin(tmp_path / "duplicates.esp", [(0x800, "Same", "A"), (0x800, "Same", "B")])
    request = ProjectSourceRequest(str(path), FormatId.PLUGIN_SSE)
    prepared = TranslationIoProjectSourcePreparer().prepare_source(request, context, role="primary", common_options=())
    service._preparer = _Preparer(prepared)
    first, second = prepared.baseline.entries
    desired = {first.entry_key: ("First imported", 3), second.entry_key: ("Second imported", 5)}
    states = dict(desired)
    if key_mode == "legacy":
        states = {replace(key, namespace=SourceNamespace.legacy()): value for key, value in desired.items()}
    elif key_mode == "bare":
        states = {first.entry_key.local_key: ("Unproved", 5)}
    elif key_mode == "wrong_original":
        states = {replace(key, original=key.original + " changed"): value for key, value in desired.items()}
    elif key_mode == "wrong_namespace":
        states = {replace(key, namespace=SourceNamespace("unrelated")): value for key, value in desired.items()}

    added = service.add_source(source_request_with_initial_entry_states(request, states), context)

    assert added.is_success, added.diagnostics
    actual = {entry.entry_key: entry for entry in lifecycle.active.variant.snapshot().entries}
    hydrated = {entry.entry_key: entry for entry in added.value.hydration.entries}
    assert len(actual) == len(hydrated) == 2
    for key, before in [(first.entry_key, first), (second.entry_key, second)]:
        expected = desired[key] if key_mode in {"qualified", "legacy"} else (before.translation, before.stage.value)
        assert (actual[key].translation, actual[key].stage.value) == expected
        assert (hydrated[key].translation, hydrated[key].stage) == expected


def test_first_gui_plugin_load_rebinds_legacy_initial_translations_to_verified_namespace(tmp_path) -> None:
    from types import SimpleNamespace

    from tests.plugin_fixtures import write_plugin
    from transbridge.converter.translation_entry_collection import TranslationEntryCollection
    from transbridge.parser.plugin_parser import PluginParser
    from transbridge.parser.xt import XT_Entry
    from transbridge.persistence.project_provisioning import TranslationIoProjectSourcePreparer
    from transbridge.ui.coordinators.parse_coordinator import ParseCoordinator

    service, lifecycle, _registry, project_ref, variant_ref, context = _setup()
    service._preparer = TranslationIoProjectSourcePreparer()
    path = write_plugin(
        tmp_path / "first-load.esp", [(0x800, "Same", "A"), (0x800, "Same", "B"), (0x801, "Other", "Plain")]
    )
    collection = TranslationEntryCollection(PluginParser().parse_plugin(path))
    assert all(entry.identity.namespace == SourceNamespace.legacy() for entry in collection)
    assert (
        collection.apply_xt_entries([
            XT_Entry(0, "Same", "NPC_:FULL", "A", "First imported", 1),
            XT_Entry(0, "Same", "NPC_:FULL", "B", "Second imported", 1),
            XT_Entry(0, "Other", "NPC_:FULL", "Plain", "Ordinary imported", 1),
        ])
        == 3
    )
    coordinator = ParseCoordinator(
        SimpleNamespace(
            context=SimpleNamespace(
                uses_authoritative_projection=True,
                project_commands=service,
                runtime_context=context,
            )
        )
    )

    restored, hydration = coordinator._commit_authoritative_source(
        str(path),
        collection,
        format_id="plugin.sse",
        expected_authority=((project_ref.identity.value, variant_ref.identity.value), 0, 0),
    )

    assert all(entry.identity.namespace != SourceNamespace.legacy() for entry in restored)
    assert {entry.original: entry.translation for entry in restored} == {
        "A": "First imported",
        "B": "Second imported",
        "Plain": "Ordinary imported",
    }
    saved = {entry.entry_key: entry for entry in lifecycle.active.variant.snapshot().entries}
    assert len(saved) == len(hydration.entries) == 3
    for entry in restored:
        assert (saved[entry.identity].translation, saved[entry.identity].stage.value) == (entry.translation, 1)


def test_multi_variant_source_remove_fails_closed_before_breaking_other_variants() -> None:
    service, lifecycle, registry, project_ref, active_ref, context = _setup(variant_count=2)
    other_ref = VariantRef(VariantId("variant-2"), project_ref.identity)
    added = service.add_source(ProjectSourceRequest("D:/fixtures/plugin.esp", FormatId.PLUGIN_SSE), context)
    assert added.is_success, added.diagnostics
    before_project = lifecycle.active.project
    assert lifecycle.active.variant is not None
    before_variant = lifecycle.active.variant.snapshot()

    removed = service.remove_source(added.value.source_id, context)

    assert not removed.is_success
    assert removed.diagnostics[0].code == "PROJECT_SOURCE_MULTI_VARIANT_MIGRATION_REQUIRED"
    assert lifecycle.active.project == before_project
    assert lifecycle.active.variant is not None and lifecycle.active.variant.snapshot() == before_variant
    assert len(registry.provide(lifecycle.active.project, active_ref, context)) == 1
    assert len(registry.provide(lifecycle.active.project, other_ref, context)) == 1
