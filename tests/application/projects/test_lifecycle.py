from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

import pytest

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io.identity import EntryKey, SourceNamespace
from transbridge.application.projects import (
    ActiveProject,
    DirtyDecision,
    LifecycleLease,
    ProjectLifecycleService,
    TransitionTarget,
)
from transbridge.application.projects.models import (
    LifecycleActivation,
    LifecycleProjectUpdate,
    LifecycleSave,
    LifecycleSnapshot,
)
from transbridge.persistence.project_lifecycle_uow import RepositoryLifecycleUnitOfWorkFactory
from transbridge.persistence.v2 import (
    ProjectDto,
    ProjectId,
    ProjectRef,
    SchemaEnvelope,
    SourceFingerprint,
    VariantAggregate,
    VariantChangeSet,
    VariantEntryState,
    VariantId,
    VariantRef,
    VariantSnapshot,
)


def _refs(project: str, variant: str) -> tuple[ProjectRef, VariantRef]:
    project_ref = ProjectRef(ProjectId(project))
    return project_ref, VariantRef(VariantId(variant), project_ref.identity)


def _project(project_ref: ProjectRef, variants: tuple[VariantRef, ...], *, revision: int = 0) -> ProjectDto:
    return ProjectDto(
        SchemaEnvelope(
            2,
            project_ref.kind,
            project_ref.identity.value,
            revision,
            {
                "name": project_ref.identity.value,
                "sources": [],
                "variant_ids": [item.identity.value for item in variants],
                "active_variant_id": None,
            },
        )
    )


def _active(
    project_ref: ProjectRef,
    variant_ref: VariantRef | None,
    *,
    revision: int = 0,
    persisted_revision: int | None = None,
    source_ref: str | None = None,
    leases: tuple[LifecycleLease, ...] = (),
) -> ActiveProject:
    variants = () if variant_ref is None else (variant_ref,)
    variant = None
    if variant_ref is not None:
        variant = VariantAggregate(VariantSnapshot(variant_ref, (), (), revision))
    return ActiveProject(
        project=_project(project_ref, variants),
        variant=variant,
        formal_variant_ref=variant_ref,
        persisted_project_revision=0,
        persisted_variant_revision=(
            (revision if persisted_revision is None else persisted_revision) if variant_ref is not None else None
        ),
        source_ref=source_ref,
        leases=leases,
    )


def _context(owner: str = "owner", run_id: str = "run") -> RequestContext:
    return RequestContext(owner_id=owner, run_id=run_id)


class _Loader:
    def __init__(self, candidates: dict[str, ActiveProject]) -> None:
        self.candidates = candidates
        self.calls: list[TransitionTarget] = []
        self.error: Exception | None = None

    def prepare_candidate(self, target: TransitionTarget, context: RequestContext) -> ActiveProject:
        self.calls.append(target)
        if self.error is not None:
            raise self.error
        assert target.project_ref is not None
        return self.candidates[target.project_ref.identity.value]


class _Leases:
    def __init__(self) -> None:
        self.acquired: list[tuple[TransitionTarget, str]] = []
        self.released: list[tuple[str, ...]] = []
        self.error: Exception | None = None

    def acquire(self, target: TransitionTarget, context: RequestContext) -> tuple[LifecycleLease, ...]:
        self.acquired.append((target, context.owner_id))
        if self.error is not None:
            raise self.error
        return (LifecycleLease(f"lease-{len(self.acquired)}", context.owner_id),)

    def release(self, leases: tuple[LifecycleLease, ...]) -> None:
        self.released.append(tuple(item.lease_id for item in leases))


class _TransactionStore:
    def __init__(self) -> None:
        self.staged: dict[str, tuple[str, object]] = {}
        self.calls: list[tuple[str, str]] = []
        self.active_pointer: tuple[str, str | None] | None = None
        self.saved_revisions: list[int] = []
        self.snapshots: list[LifecycleSnapshot] = []
        self.fail_stage: str | None = None
        self.fail_begin = False
        self.fail_commit = False
        self.fail_rollback = False
        self.before_commit: Callable[[], None] | None = None

    def begin(self, transaction_id: str) -> None:
        self.calls.append(("begin", transaction_id))
        if self.fail_begin:
            raise OSError("injected begin failure")

    def stage_save(self, transaction_id: str, save: LifecycleSave) -> None:
        self._stage(transaction_id, "save", save)

    def stage_project_update(self, transaction_id: str, update: LifecycleProjectUpdate) -> None:
        self._stage(transaction_id, "project-update", update)

    def stage_activate(self, transaction_id: str, activation: LifecycleActivation) -> None:
        self._stage(transaction_id, "activate", activation)

    def stage_snapshot(self, transaction_id: str, snapshot: LifecycleSnapshot) -> None:
        self._stage(transaction_id, "snapshot", snapshot)

    def commit(self, transaction_id: str) -> None:
        self.calls.append(("commit", transaction_id))
        if self.before_commit is not None:
            self.before_commit()
        if self.fail_commit:
            raise OSError("injected commit failure")
        kind, value = self.staged.pop(transaction_id)
        if kind == "save":
            save = value
            assert isinstance(save, LifecycleSave)
            self.saved_revisions.append(-1 if save.variant is None else save.variant.revision)
        elif kind == "project-update":
            update = value
            assert isinstance(update, LifecycleProjectUpdate)
            self.saved_revisions.append(update.project.envelope.revision)
        elif kind == "activate":
            activation = value
            assert isinstance(activation, LifecycleActivation)
            if activation.candidate_project is None:
                self.active_pointer = None
            else:
                project_id = activation.candidate_project.envelope.identity
                self.active_pointer = (
                    project_id,
                    None
                    if activation.candidate_variant_ref is None
                    else activation.candidate_variant_ref.identity.value,
                )
        else:
            assert isinstance(value, LifecycleSnapshot)
            self.snapshots.append(value)

    def rollback(self, transaction_id: str) -> None:
        self.calls.append(("rollback", transaction_id))
        if self.fail_rollback:
            raise OSError("injected rollback failure")
        self.staged.pop(transaction_id, None)

    def _stage(self, transaction_id: str, kind: str, value: object) -> None:
        self.calls.append((f"stage-{kind}", transaction_id))
        if self.fail_stage == kind:
            raise OSError(f"injected {kind} staging failure")
        self.staged[transaction_id] = (kind, value)


@dataclass
class _Harness:
    service: ProjectLifecycleService
    loader: _Loader
    leases: _Leases
    store: _TransactionStore


def _harness(
    active: ActiveProject | None,
    candidates: dict[str, ActiveProject],
    *,
    event: Callable | None = None,
) -> _Harness:
    loader = _Loader(candidates)
    leases = _Leases()
    store = _TransactionStore()
    sequence = iter(f"token-{index}" for index in range(100))
    factory = RepositoryLifecycleUnitOfWorkFactory(store, lambda: next(sequence))
    service = ProjectLifecycleService(
        loader,
        factory,
        active=active,
        leases=leases,
        token_factory=lambda: next(sequence),
        event_publisher=event,
    )
    return _Harness(service, loader, leases, store)


def _prepare_token(result) -> str:
    assert result.outcome is OperationOutcome.COMPLETED
    assert result.value is not None
    return result.value["token"]


def test_activation_capture_skips_clean_candidate_record_rewrites() -> None:
    project_ref, variant_ref = _refs("project-a", "variant-a")
    clean = _active(project_ref, variant_ref, revision=7, persisted_revision=7)

    activation = LifecycleActivation.capture(None, clean)

    assert not activation.write_candidate_project
    assert not activation.write_candidate_variant


def test_activation_capture_writes_only_dirty_candidate_records() -> None:
    project_ref, variant_ref = _refs("project-a", "variant-a")
    dirty_variant = _active(project_ref, variant_ref, revision=8, persisted_revision=7)

    activation = LifecycleActivation.capture(None, dirty_variant)

    assert not activation.write_candidate_project
    assert activation.write_candidate_variant


def test_project_update_commits_only_project_and_preserves_dirty_variant() -> None:
    project_ref, variant_ref = _refs("project-a", "variant-a")
    active = _active(project_ref, variant_ref, revision=8, persisted_revision=7)
    harness = _harness(active, {})
    old_variant = harness.service.active.variant
    data = dict(active.project.envelope.data)
    data["remote_bindings"] = {
        "paratranz": {
            "project_id": 42,
            "project_name": "Cloud",
            "endpoint": "https://paratranz.cn",
        }
    }
    updated = ProjectDto(SchemaEnvelope(2, project_ref.kind, project_ref.identity.value, 1, data))

    result = harness.service.commit_project_update(updated, 0, _context())

    assert result.outcome is OperationOutcome.COMPLETED
    assert harness.store.calls[1][0] == "stage-project-update"
    assert harness.service.active.variant is old_variant
    assert harness.service.active.variant.revision == 8
    assert harness.service.active.persisted_variant_revision == 7
    assert harness.service.active.persisted_project_revision == 1


def test_project_update_failure_rolls_back_without_projection_or_active_change() -> None:
    project_ref, variant_ref = _refs("project-a", "variant-a")
    active = _active(project_ref, variant_ref)
    events = []
    harness = _harness(active, {}, event=events.append)
    harness.store.fail_commit = True
    data = dict(active.project.envelope.data)
    data["remote_bindings"] = {}
    updated = ProjectDto(SchemaEnvelope(2, project_ref.kind, project_ref.identity.value, 1, data))

    result = harness.service.commit_project_update(updated, 0, _context())

    assert result.outcome is OperationOutcome.FAILED
    assert harness.service.active is active
    assert harness.service.generation == 0
    assert events == []
    assert any(call[0] == "rollback" for call in harness.store.calls)


def test_cancel_dirty_transition_has_zero_save_load_or_pointer_side_effects() -> None:
    old_project, old_variant = _refs("old-project", "old-variant")
    new_project, new_variant = _refs("new-project", "new-variant")
    old = _active(old_project, old_variant, revision=2, persisted_revision=1)
    harness = _harness(old, {new_project.identity.value: _active(new_project, new_variant)})

    result = harness.service.prepare_transition(
        TransitionTarget(new_project, new_variant),
        _context(),
        dirty_decision=DirtyDecision.CANCEL,
    )

    assert result.outcome is OperationOutcome.CANCELLED
    assert harness.service.active is old
    assert harness.loader.calls == []
    assert harness.store.calls == []
    assert harness.leases.acquired == []


def test_save_or_target_load_failure_keeps_old_dirty_context_usable() -> None:
    old_project, old_variant = _refs("old-project", "old-variant")
    new_project, new_variant = _refs("new-project", "new-variant")
    old = _active(old_project, old_variant, revision=2, persisted_revision=1)
    harness = _harness(old, {new_project.identity.value: _active(new_project, new_variant)})
    harness.store.fail_commit = True

    save_failed = harness.service.prepare_transition(
        TransitionTarget(new_project, new_variant),
        _context(),
        dirty_decision=DirtyDecision.SAVE,
    )
    assert save_failed.diagnostics[0].code == "ACTIVE_SAVE_FAILED"
    assert harness.service.active is old
    assert harness.service.active.dirty
    assert harness.loader.calls == []

    harness.store.fail_commit = False
    harness.loader.error = ValueError("invalid target schema")
    load_failed = harness.service.prepare_transition(
        TransitionTarget(new_project, new_variant),
        _context(),
        dirty_decision=DirtyDecision.DISCARD,
    )
    assert load_failed.diagnostics[0].code == "LIFECYCLE_PREPARE_FAILED"
    assert harness.service.active is old
    assert harness.leases.released == [("lease-1",)]


def test_commit_is_atomic_for_active_state_and_projection_publishes_after_swap() -> None:
    old_project, old_variant = _refs("old-project", "old-variant")
    new_project, new_variant = _refs("new-project", "new-variant")
    old_lease = LifecycleLease("old-lease", "owner")
    old = _active(old_project, old_variant, leases=(old_lease,))
    candidate = _active(new_project, new_variant, revision=5, persisted_revision=5)
    observed: list[str] = []
    service_box: list[ProjectLifecycleService] = []

    def publish(_event) -> None:
        active = service_box[0].active
        assert active is not None
        observed.append(active.project_ref.identity.value)

    harness = _harness(old, {new_project.identity.value: candidate}, event=publish)
    service_box.append(harness.service)
    token = _prepare_token(harness.service.prepare_transition(TransitionTarget(new_project, new_variant), _context()))

    assert harness.service.active is old
    assert harness.store.active_pointer is None
    committed = harness.service.commit_transition(token, _context())

    assert committed.outcome is OperationOutcome.COMPLETED
    assert harness.service.active is not old
    assert harness.service.active.project_ref == new_project
    assert harness.store.active_pointer == ("new-project", "new-variant")
    assert observed == ["new-project"]
    assert harness.leases.released == [("old-lease",)]


def test_reference_swap_failure_rolls_back_and_releases_candidate_even_if_cleanup_fails() -> None:
    old_project, old_variant = _refs("old-project", "old-variant")
    new_project, new_variant = _refs("new-project", "new-variant")
    old = _active(old_project, old_variant)
    harness = _harness(old, {new_project.identity.value: _active(new_project, new_variant)})
    token = _prepare_token(harness.service.prepare_transition(TransitionTarget(new_project, new_variant), _context()))
    harness.store.fail_commit = True
    harness.store.fail_rollback = True

    result = harness.service.commit_transition(token, _context())

    assert result.diagnostics[0].code == "LIFECYCLE_COMMIT_FAILED"
    assert harness.service.active is old
    assert harness.store.active_pointer is None
    assert harness.leases.released == [("lease-1",)]


def test_uow_begin_failure_is_structured_and_keeps_old_active_state() -> None:
    old_project, old_variant = _refs("old-project", "old-variant")
    new_project, new_variant = _refs("new-project", "new-variant")
    old = _active(old_project, old_variant)
    harness = _harness(old, {new_project.identity.value: _active(new_project, new_variant)})
    token = _prepare_token(harness.service.prepare_transition(TransitionTarget(new_project, new_variant), _context()))
    harness.store.fail_begin = True

    result = harness.service.commit_transition(token, _context())

    assert result.diagnostics[0].code == "LIFECYCLE_COMMIT_FAILED"
    assert harness.service.active is old
    assert harness.leases.released == [("lease-1",)]


def test_prepared_token_is_owner_bound_one_shot_and_stale_double_click_is_rejected() -> None:
    project_a, variant_a = _refs("project-a", "variant-a")
    project_b, variant_b = _refs("project-b", "variant-b")
    candidates = {
        project_a.identity.value: _active(project_a, variant_a),
        project_b.identity.value: _active(project_b, variant_b),
    }
    harness = _harness(None, candidates)
    token_a = _prepare_token(harness.service.prepare_transition(TransitionTarget(project_a, variant_a), _context()))
    token_b = _prepare_token(harness.service.prepare_transition(TransitionTarget(project_b, variant_b), _context()))

    wrong_owner = harness.service.commit_transition(token_a, _context("other"))
    assert wrong_owner.diagnostics[0].code == "PREPARED_TRANSITION_OWNER_MISMATCH"
    assert harness.service.commit_transition(token_a, _context()).outcome is OperationOutcome.COMPLETED
    replay = harness.service.commit_transition(token_a, _context())
    stale = harness.service.commit_transition(token_b, _context())

    assert replay.diagnostics[0].code == "PREPARED_TRANSITION_INVALID"
    assert stale.diagnostics[0].code == "PREPARED_TRANSITION_STALE"
    assert harness.leases.released == [("lease-2",)]


def test_edit_after_prepare_invalidates_transition_before_pointer_commit() -> None:
    old_project, old_variant = _refs("old-project", "old-variant")
    new_project, new_variant = _refs("new-project", "new-variant")
    old = _active(old_project, old_variant, revision=2, persisted_revision=2)
    harness = _harness(old, {new_project.identity.value: _active(new_project, new_variant)})
    token = _prepare_token(harness.service.prepare_transition(TransitionTarget(new_project, new_variant), _context()))
    assert old.variant is not None
    old.variant.commit(
        VariantChangeSet(old_variant, 2, (), (), (), "edit-run"),
        RequestContext(
            owner_id="owner",
            run_id="edit-run",
            project_id=old_project.identity.value,
            variant_id=old_variant.identity.value,
        ),
    )

    result = harness.service.commit_transition(token, _context())

    assert result.diagnostics[0].code == "PREPARED_TRANSITION_STALE"
    assert harness.service.active is old
    assert harness.store.active_pointer is None
    assert harness.leases.released == [("lease-1",)]


def test_formatting_transition_receipt_does_not_change_activation_or_event() -> None:
    old_project, old_variant = _refs("old", "old-main")
    new_project, new_variant = _refs("new", "new-main")
    active = _active(old_project, old_variant)
    events = []
    harness = _harness(active, {"new": _active(new_project, new_variant)}, event=events.append)
    target = TransitionTarget(new_project, new_variant)
    receipt = harness.service.prepare_transition(target, _context()).value
    token = receipt["token"]
    receipt["old"].clear()
    receipt["candidate"].clear()
    receipt["target"].clear()
    receipt["leases"].clear()
    receipt.clear()

    committed = harness.service.commit_transition(token, _context())

    assert committed.is_success
    assert committed.value["project_id"] == "new"
    assert events[0].old["project_id"] == "old"
    assert events[0].current == committed.value
    assert harness.service.active.leases == (LifecycleLease("lease-1", "owner"),)


def test_projection_event_failure_does_not_revert_committed_domain_state() -> None:
    project, variant = _refs("project", "variant")

    def fail_event(_event) -> None:
        raise RuntimeError("projection failed")

    harness = _harness(None, {project.identity.value: _active(project, variant)}, event=fail_event)
    token = _prepare_token(harness.service.prepare_transition(TransitionTarget(project, variant), _context()))

    result = harness.service.commit_transition(token, _context())

    assert result.outcome is OperationOutcome.COMPLETED
    assert [item.code for item in result.diagnostics] == ["PROJECTION_EVENT_FAILED"]
    assert harness.service.active is not None
    assert harness.service.active.project_ref == project


def test_snapshot_load_keeps_formal_current_pointer_and_snapshot_save_does_not_change_it() -> None:
    project, variant = _refs("project", "formal-variant")
    source_ref = "快照/very-long-" + "路径" * 100
    candidate = _active(project, variant, revision=7, persisted_revision=7, source_ref=source_ref)
    harness = _harness(None, {project.identity.value: candidate})
    target = TransitionTarget(project, variant, snapshot_ref=source_ref)
    token = _prepare_token(harness.service.prepare_transition(target, _context()))
    assert harness.service.commit_transition(token, _context()).outcome is OperationOutcome.COMPLETED
    pointer = harness.store.active_pointer

    saved = harness.service.save_snapshot("审阅 快照", _context())

    assert saved.outcome is OperationOutcome.COMPLETED
    assert saved.value is not None and saved.value["current_pointer_changed"] is False
    assert harness.store.active_pointer == pointer == ("project", "formal-variant")
    assert harness.store.snapshots[0].formal_variant_ref == variant
    assert harness.service.active is not None
    assert harness.service.active.source_ref == source_ref


def test_snapshot_captures_unsaved_variant_without_requiring_a_formal_save() -> None:
    project, variant = _refs("project", "variant")
    active = _active(project, variant, revision=2, persisted_revision=2)
    assert active.variant is not None
    namespace = SourceNamespace("test:unsaved-snapshot")
    entry = VariantEntryState(EntryKey(namespace, "entry"), "未保存的译文", 1, ("review",))
    changed = active.variant.commit(
        VariantChangeSet(variant, 2, (SourceFingerprint(namespace, "a" * 64),), (entry,), (), "edit"),
        _context(run_id="edit"),
    )
    assert changed == 3
    assert active.dirty
    harness = _harness(active, {})

    saved = harness.service.save_snapshot("ParaTranz-下载前", _context())

    assert saved.is_success
    assert harness.store.saved_revisions == []
    assert len(harness.store.snapshots) == 1
    snapshot = harness.store.snapshots[0]
    assert snapshot.variant.entries == (entry,)
    assert snapshot.variant.revision == active.variant.revision
    assert active.persisted_variant_revision == 2
    assert active.dirty


def test_export_revision_lease_fails_closed_after_variant_revision_changes() -> None:
    project, variant = _refs("project", "variant")
    active = _active(project, variant, revision=2, persisted_revision=2)
    harness = _harness(active, {})
    acquired = harness.service.acquire_export_lease(_context())
    assert acquired.value is not None
    token = acquired.value["token"]
    assert active.variant is not None
    active.variant.commit(
        VariantChangeSet(variant, 2, (), (), (), "mutation-run"),
        RequestContext(
            owner_id="owner",
            run_id="mutation-run",
            project_id=project.identity.value,
            variant_id=variant.identity.value,
        ),
    )

    changed = harness.service.validate_export_lease(token, _context())
    replay = harness.service.validate_export_lease(token, _context())

    assert changed.diagnostics[0].code == "EXPORT_VARIANT_REVISION_CHANGED"
    assert replay.diagnostics[0].code == "EXPORT_REVISION_LEASE_INVALID"


def test_export_receipt_is_independent_of_the_registered_revision() -> None:
    project, variant = _refs("project", "variant")
    harness = _harness(_active(project, variant), {})
    receipt = harness.service.acquire_export_lease(_context()).value
    expected = receipt.copy()
    receipt.clear()

    validated = harness.service.validate_export_lease(expected["token"], _context())

    assert validated.is_success
    assert validated.value == expected


def test_export_lease_rejects_another_owner_without_consuming_the_receipt() -> None:
    project, variant = _refs("project", "variant")
    service = _harness(_active(project, variant), {}).service
    receipt = service.acquire_export_lease(_context()).value
    assert receipt is not None
    token = receipt["token"]

    rejected = service.validate_export_lease(token, _context(owner="other"))
    assert rejected.diagnostics[0].code == "EXPORT_REVISION_LEASE_OWNER_MISMATCH"
    assert service.validate_export_lease(token, _context()).value == receipt
    assert service.validate_export_lease(token, _context()).diagnostics[0].code == "EXPORT_REVISION_LEASE_INVALID"


def test_active_variant_command_is_revision_checked_and_publishes_after_commit() -> None:
    project, variant = _refs("project", "variant")
    active = _active(project, variant, revision=2, persisted_revision=2)
    events = []
    harness = _harness(active, {}, event=events.append)
    context = RequestContext(
        owner_id="owner",
        run_id="mutation-run",
        project_id=project.identity.value,
        variant_id=variant.identity.value,
    )

    committed = harness.service.commit_active_variant(
        VariantChangeSet(variant, 2, (), (), (), "mutation-run"),
        context,
        expected_project_revision=0,
    )
    stale = harness.service.commit_active_variant(
        VariantChangeSet(variant, 2, (), (), (), "mutation-run"),
        context,
        expected_project_revision=0,
    )

    assert committed.outcome is OperationOutcome.COMPLETED
    assert harness.service.active is not None and harness.service.active.variant is not None
    assert harness.service.active.variant.revision == 3
    assert harness.service.active.dirty
    assert harness.service.generation == 1
    assert [event.name for event in events] == ["active-variant-updated"]
    assert stale.diagnostics[0].code == "ACTIVE_VARIANT_REVISION_CHANGED"
    assert harness.service.active.variant.revision == 3


@pytest.mark.parametrize("operation", ["variant", "content", "unchanged"])
@pytest.mark.parametrize("allow", [True, False])
def test_guarded_commands_only_publish_once_during_the_guard(operation: str, allow: bool) -> None:
    project, variant = _refs("project", "variant")
    active = _active(project, variant)
    events = []
    harness = _harness(active, {}, event=events.append)
    retained = []

    def guard(publish):
        retained.append(publish)
        if allow:
            publish()
            publish()

    if operation == "variant":
        result = harness.service.commit_active_variant(
            VariantChangeSet(variant, 0, (), (), (), "run"),
            _context(),
            expected_project_revision=0,
            commit_mutation=guard,
        )
    else:
        candidate = replace(active.variant.snapshot(), revision=int(operation == "content"))
        result = harness.service.commit_active_content(
            active.project,
            candidate,
            _context(),
            expected_project_revision=0,
            expected_variant_revision=0,
            commit_mutation=guard,
        )

    assert result.is_success == allow
    if not allow:
        assert result.diagnostics[0].code == "ACTIVE_CONTENT_NOT_AUTHORIZED"
    retained[0]()
    expected_revision = int(allow and operation != "unchanged")
    assert harness.service.generation == expected_revision
    assert harness.service.active.variant.revision == expected_revision
    assert len(events) == expected_revision


def test_save_uses_immutable_revision_capture_and_keeps_later_mutation_dirty() -> None:
    project, variant = _refs("project", "variant")
    active = _active(project, variant, revision=2, persisted_revision=1)
    harness = _harness(active, {})
    assert active.variant is not None

    def mutate_during_commit() -> None:
        active.variant.commit(
            VariantChangeSet(variant, 2, (), (), (), "later-run"),
            RequestContext(
                owner_id="owner",
                run_id="later-run",
                project_id=project.identity.value,
                variant_id=variant.identity.value,
            ),
        )

    harness.store.before_commit = mutate_during_commit
    result = harness.service.save_active(_context())

    assert result.is_success, result.diagnostics
    assert harness.store.saved_revisions == [2]
    assert harness.service.active is not None
    assert harness.service.active.variant is active.variant
    assert harness.service.active.persisted_variant_revision == 2
    assert harness.service.active.dirty


@pytest.mark.parametrize(
    "expected",
    [
        None,
        ("other", 0, "variant", 2),
        ("project", 1, "variant", 2),
        ("project", 0, "other", 2),
        ("project", 0, "variant", 1),
    ],
)
def test_guarded_save_rejects_changed_identity_or_revision_before_writing(expected) -> None:
    project, variant = _refs("project", "variant")
    active = _active(project, variant, revision=2, persisted_revision=1)
    harness = _harness(active, {})

    result = harness.service.save_active(_context(), expected_active_signature=expected)

    assert not result.is_success
    assert result.diagnostics[0].code == "ACTIVE_SAVE_TARGET_CHANGED"
    assert harness.store.calls == []
    assert harness.service.active is active and active.dirty


def test_guarded_save_persists_the_confirmed_target() -> None:
    project, variant = _refs("project", "variant")
    harness = _harness(_active(project, variant, revision=2, persisted_revision=1), {})

    result = harness.service.save_active(_context(), expected_active_signature=("project", 0, "variant", 2))

    assert result.is_success
    assert harness.store.saved_revisions == [2]
    assert not harness.service.active.dirty


def test_project_only_dirty_state_saves_without_requiring_an_active_variant() -> None:
    project = ProjectRef(ProjectId("project-only"))
    active = ActiveProject(
        project=_project(project, (), revision=2),
        variant=None,
        formal_variant_ref=None,
        persisted_project_revision=1,
        persisted_variant_revision=None,
    )
    harness = _harness(active, {})

    result = harness.service.save_active(_context())

    assert result.outcome is OperationOutcome.COMPLETED
    assert harness.store.saved_revisions == [-1]
    assert harness.service.active is not None
    assert not harness.service.active.dirty


def test_empty_project_and_close_transition_are_supported() -> None:
    project = ProjectRef(ProjectId("empty-project"))
    candidate = _active(project, None)
    harness = _harness(None, {project.identity.value: candidate})
    open_token = _prepare_token(harness.service.prepare_transition(TransitionTarget(project), _context()))
    assert harness.service.commit_transition(open_token, _context()).outcome is OperationOutcome.COMPLETED

    close_token = _prepare_token(harness.service.prepare_transition(TransitionTarget.close(), _context()))
    assert harness.service.commit_transition(close_token, _context()).outcome is OperationOutcome.COMPLETED
    assert harness.service.active is None
    assert harness.store.active_pointer is None


def test_multi_source_candidate_survives_prepare_commit_without_namespace_collapse() -> None:
    project, variant = _refs("multi-project", "multi-variant")
    namespace_a = SourceNamespace.from_fingerprint("esp", "a" * 64)
    namespace_b = SourceNamespace.from_fingerprint("json", "b" * 64)
    fingerprints = (
        SourceFingerprint(namespace_a, "a" * 64),
        SourceFingerprint(namespace_b, "b" * 64),
    )
    aggregate = VariantAggregate(VariantSnapshot(variant, fingerprints, (), revision=4))
    candidate = ActiveProject(
        project=_project(project, (variant,)),
        variant=aggregate,
        formal_variant_ref=variant,
        persisted_project_revision=0,
        persisted_variant_revision=4,
    )
    harness = _harness(None, {project.identity.value: candidate})

    token = _prepare_token(harness.service.prepare_transition(TransitionTarget(project, variant), _context()))
    assert harness.service.commit_transition(token, _context()).outcome is OperationOutcome.COMPLETED

    assert harness.service.active is not None and harness.service.active.variant is aggregate
    assert harness.service.active.variant.snapshot().source_fingerprints == fingerprints
