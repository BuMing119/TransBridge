# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Two-phase Project/Variant lifecycle service.

No projection changes until ``commit_transition`` succeeds.  Prepared tokens
and export revision leases are one-shot and owner-bound.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import replace
import logging
import secrets
from threading import RLock
from types import EllipsisType
from typing import Any, cast

from transbridge.application.contracts import (
    Diagnostic,
    DiagnosticSeverity,
    DomainError,
    ErrorCategory,
    OperationResult,
    RequestContext,
)
from transbridge.persistence.v2.ids import VariantRef
from transbridge.persistence.v2.translation_epochs import changed_translation_keys, publish_alignment_epochs
from transbridge.persistence.v2.variant import VariantChangeSet, VariantSnapshot

from .active_edit_rules import (
    build_content_candidate,
    require_edit_target,
    validate_content_edit,
    validate_project_update,
    validate_variant_edit,
)
from .export_leases import ExportLeaseRegistry
from .lifecycle_commit import commit_lifecycle_change, notify_committed_projection, publish_guarded
from .models import (
    ActiveProject,
    DirtyDecision,
    LifecycleActivation,
    LifecycleEvent,
    LifecycleLease,
    LifecycleProjectUpdate,
    LifecycleSave,
    LifecycleSnapshot,
    TransitionTarget,
)
from .ports import (
    CandidateLoaderPort,
    LifecycleLeasePort,
    LifecycleUnitOfWorkFactoryPort,
    NullLifecycleLeasePort,
)
from .provisioning import ProjectProvisioningCommit
from .save_changes import (
    acknowledge_saved_changes,
    project_needs_encoding_defaults,
    rebase_committed_variant_save,
    reconciled_translation_keys,
    validate_save_target,
)
from .save_result import active_save_result, translations_were_saved
from .source_inputs import MissingProjectSourceInput
from .source_references import (
    PendingSourceReferences,
    PendingSourceReferenceUpdate,
    capture_pending_references,
    update_pending_reference,
)
from .transition_preparation import (
    ActiveSignature,
    PreparedState,
    active_signature,
    prepare_transition_candidate,
    release_leases,
)


class ProjectLifecycleService:
    def __init__(
        self,
        loader: CandidateLoaderPort,
        unit_of_work: LifecycleUnitOfWorkFactoryPort,
        *,
        active: ActiveProject | None = None,
        leases: LifecycleLeasePort | None = None,
        token_factory: Callable[[], str] | None = None,
        event_publisher: Callable[[LifecycleEvent], None] | None = None,
    ) -> None:
        self._loader = loader
        self._unit_of_work = unit_of_work
        self._active = active
        self._leases = leases or NullLifecycleLeasePort()
        self._token_factory = token_factory or (lambda: secrets.token_urlsafe(24))
        self._event_publisher = event_publisher
        self._generation = 0
        self._prepared: dict[str, PreparedState] = {}
        self._exports = ExportLeaseRegistry()
        self._issued_tokens: set[str] = set()
        self._lock = RLock()
        self._save_in_flight = False
        self._pending_variant_check: tuple[VariantRef, Callable[[RequestContext], OperationResult]] | None = None

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    @property
    def active(self) -> ActiveProject | None:
        with self._lock:
            return self._active

    def active_variant_snapshot(self) -> tuple[VariantSnapshot, int] | None:
        """Capture the Variant and its Project revision under the lifecycle lock."""
        with self._lock:
            active = self._active
            if active is None or active.variant is None:
                return None
            return active.variant.snapshot(), active.project.envelope.revision

    def capture_pending_source_references(self, signature: ActiveSignature) -> PendingSourceReferences | None:
        with self._lock:
            active = self._active
            if active is None or self._save_in_flight or self._variant_save_needs_confirmation(active):
                return None
            return capture_pending_references(active, self._generation, signature)

    def update_pending_source_reference(self, update: PendingSourceReferenceUpdate) -> bool:
        with self._lock:
            active = self._active
            if active is None or self._save_in_flight or self._variant_save_needs_confirmation(active):
                return False
            updated = update_pending_reference(active, self._generation, update)
            if updated is None:
                return False
            self._active = updated
            return True

    def _variant_save_needs_confirmation(self, active: ActiveProject) -> bool:
        pending = self._pending_variant_check
        return pending is not None and pending[0] == active.formal_variant_ref

    def defer_variant_save_check(
        self, variant_ref: VariantRef, check: Callable[[RequestContext], OperationResult]
    ) -> None:
        with self._lock:
            self._pending_variant_check = variant_ref, check

    def _check_pending_variant_save(self, active: ActiveProject, context: RequestContext) -> OperationResult | None:
        pending = self._pending_variant_check
        if pending is None or pending[0] != active.formal_variant_ref:
            return None
        result = pending[1](context)
        if result.is_success and self._pending_variant_check is pending:
            self._pending_variant_check = None
        return result

    def prepare_transition(
        self,
        target: TransitionTarget,
        context: RequestContext,
        *,
        dirty_decision: DirtyDecision | None = None,
        prepare_candidate: Callable[[ActiveProject | None], None] | None = None,
        expected_active_signature: ActiveSignature | EllipsisType = Ellipsis,
    ) -> OperationResult[dict[str, Any]]:
        with self._lock:
            if dirty_decision is not None and not isinstance(dirty_decision, DirtyDecision):
                try:
                    dirty_decision = DirtyDecision(dirty_decision)
                except ValueError:
                    return _failed(
                        "DIRTY_DECISION_INVALID",
                        "Dirty decision must be save, discard, or cancel.",
                        ErrorCategory.INPUT,
                        context,
                    )
            if (
                context.project_id is not None
                and target.project_ref is not None
                and context.project_id != target.project_ref.identity.value
            ):
                return _failed(
                    "PROJECT_CONTEXT_MISMATCH",
                    "The request context targets a different Project.",
                    ErrorCategory.PERMISSION,
                    context,
                )
            if (
                context.variant_id is not None
                and target.variant_ref is not None
                and context.variant_id != target.variant_ref.identity.value
            ):
                return _failed(
                    "VARIANT_CONTEXT_MISMATCH",
                    "The request context targets a different Variant.",
                    ErrorCategory.PERMISSION,
                    context,
                )
            if expected_active_signature is not Ellipsis and expected_active_signature != active_signature(
                self._active
            ):
                return _failed(
                    "PREPARED_TRANSITION_STALE",
                    "The active lifecycle changed while the target Project was being prepared.",
                    ErrorCategory.CONFLICT,
                    context,
                )
            if self._active is not None and self._active.dirty:
                if dirty_decision is None:
                    return _failed(
                        "DIRTY_DECISION_REQUIRED",
                        "The active Project or Variant has unpersisted changes and requires an explicit decision.",
                        ErrorCategory.PREREQUISITE,
                        context,
                    )
                if dirty_decision is DirtyDecision.CANCEL:
                    return OperationResult.cancelled(
                        Diagnostic(
                            "LIFECYCLE_TRANSITION_CANCELLED",
                            "The lifecycle transition was cancelled before target loading.",
                            DiagnosticSeverity.INFO,
                            ErrorCategory.CANCELLED,
                        ),
                        run_id=context.run_id,
                    )
                if dirty_decision is DirtyDecision.SAVE:
                    saved = self.save_active(context)
                    if not saved.is_success and not translations_were_saved(saved):
                        return cast(OperationResult[dict[str, Any]], saved)

            try:
                prepared = prepare_transition_candidate(
                    target,
                    context,
                    loader=self._loader,
                    leases=self._leases,
                    active=self._active,
                    generation=self._generation,
                    create_token=self._new_token,
                    prepare_candidate=prepare_candidate,
                )
                self._prepared[prepared.public["token"]] = prepared
                return OperationResult.completed(deepcopy(prepared.public), run_id=context.run_id)
            except Exception as exc:  # noqa: BLE001 - map adapter failures without leaking details
                return _from_exception(exc, "LIFECYCLE_PREPARE_FAILED", context)

    def commit_transition(self, token: str, context: RequestContext) -> OperationResult[dict[str, Any]]:
        with self._lock:
            prepared = self._prepared.get(token)
            if prepared is None:
                return _failed(
                    "PREPARED_TRANSITION_INVALID",
                    "The prepared transition is unknown, expired, or already consumed.",
                    ErrorCategory.CONFLICT,
                    context,
                )
            if prepared.public["owner_id"] != context.owner_id:
                return _failed(
                    "PREPARED_TRANSITION_OWNER_MISMATCH",
                    "The prepared transition belongs to another owner.",
                    ErrorCategory.PERMISSION,
                    context,
                )
            self._prepared.pop(token)
            if prepared.public["expected_generation"] != self._generation or prepared.old_signature != active_signature(
                self._active
            ):
                self._safe_release(prepared.leases)
                return _failed(
                    "PREPARED_TRANSITION_STALE",
                    "The active lifecycle changed after this transition was prepared.",
                    ErrorCategory.CONFLICT,
                    context,
                )

            old = self._active
            activation = prepared.activation or LifecycleActivation.capture(old, prepared.candidate)
            try:
                diagnostics = list(
                    commit_lifecycle_change(
                        self._unit_of_work, lambda transaction: transaction.stage_activate(activation)
                    )
                )
            except Exception as exc:  # noqa: BLE001 - rollback is part of the application contract
                self._safe_release(prepared.leases)
                return _from_exception(exc, "LIFECYCLE_COMMIT_FAILED", context)

            activated = prepared.candidate
            if activated is not None and activated.variant is not None:
                assert activation.candidate_variant is not None
                activated.variant.rebase_project_revision(
                    activation.candidate_project.envelope.revision, activation.candidate_variant.revision
                )
                activated = replace(
                    activated,
                    persisted_project_revision=activation.candidate_project.envelope.revision,
                    persisted_variant_revision=activation.candidate_variant.revision,
                )
            elif activated is not None:
                assert activation.candidate_project is not None
                activated = replace(
                    activated,
                    persisted_project_revision=activation.candidate_project.envelope.revision,
                )
            return self._publish_activation(old, activated, diagnostics, context, preparation_leases=prepared.leases)

    def commit_catalog_change(self, prepare, context: RequestContext) -> OperationResult[dict[str, Any]]:
        """Prepare a detached catalog candidate and reuse the activation boundary."""
        with self._lock:
            try:
                candidate, activation = prepare(self._active)
                token = self._new_token()
                self._prepared[token] = PreparedState(
                    {
                        "token": token,
                        "owner_id": context.owner_id,
                        "expected_generation": self._generation,
                        "old": None if self._active is None else self._active.summary(),
                        "candidate": candidate.summary(),
                        "target": TransitionTarget(candidate.project_ref, candidate.formal_variant_ref).to_dict(),
                        "leases": [],
                    },
                    candidate,
                    (),
                    active_signature(self._active),
                    activation,
                )
                return self.commit_transition(token, context)
            except Exception as exc:
                return _from_exception(exc, "VARIANT_CATALOG_CHANGE_FAILED", context)

    def load_catalog_candidate(self, target: TransitionTarget, context: RequestContext) -> ActiveProject:
        """Load detached state for a catalog command without publishing it."""
        return self._loader.prepare_candidate(target, context)

    def commit_provisioning(
        self,
        provisioning: ProjectProvisioningCommit,
        candidate: ActiveProject,
        expected_generation: int,
        expected_active_signature: tuple[str, int, str | None, int | None] | None,
        context: RequestContext,
    ) -> OperationResult[dict[str, Any]]:
        """Publish a new Project while holding the lifecycle generation lock."""

        with self._lock:
            if expected_generation != self._generation or expected_active_signature != active_signature(self._active):
                return _failed(
                    "PROJECT_PROVISIONING_STALE",
                    "The active lifecycle changed after the Project preview was prepared.",
                    ErrorCategory.CONFLICT,
                    context,
                )
            if self._active is not None and self._active.dirty:
                return _failed(
                    "ACTIVE_SAVE_REQUIRED",
                    "Save or discard the active Project changes before creating another Project.",
                    ErrorCategory.PREREQUISITE,
                    context,
                )
            if candidate.project_ref != provisioning.project_ref:
                return _failed(
                    "PROJECT_PROVISIONING_CANDIDATE_MISMATCH",
                    "The prepared Project candidate does not match its persistence mutation.",
                    ErrorCategory.CONFLICT,
                    context,
                )
            if candidate.formal_variant_ref != provisioning.variant_ref or candidate.variant is None:
                return _failed(
                    "PROJECT_PROVISIONING_VARIANT_MISMATCH",
                    "The prepared default Variant does not match its persistence mutation.",
                    ErrorCategory.CONFLICT,
                    context,
                )
            if candidate.variant.snapshot() != provisioning.variant:
                return _failed(
                    "PROJECT_PROVISIONING_SNAPSHOT_MISMATCH",
                    "The prepared Variant changed before Project publication.",
                    ErrorCategory.CONFLICT,
                    context,
                )

            old = self._active
            try:
                diagnostics = list(
                    commit_lifecycle_change(
                        self._unit_of_work, lambda transaction: transaction.stage_provisioning(provisioning)
                    )
                )
            except Exception as exc:  # noqa: BLE001 - rollback is part of the application contract
                return _from_exception(exc, "PROJECT_PROVISIONING_COMMIT_FAILED", context)

            activated = replace(
                candidate,
                persisted_project_revision=provisioning.project.envelope.revision,
                persisted_variant_revision=provisioning.variant.revision,
            )
            return self._publish_activation(old, activated, diagnostics, context)

    def _publish_activation(
        self,
        old: ActiveProject | None,
        activated: ActiveProject | None,
        diagnostics: list[Diagnostic],
        context: RequestContext,
        *,
        preparation_leases: tuple[LifecycleLease, ...] = (),
    ) -> OperationResult[dict[str, Any]]:
        """Publish the committed activation under the lifecycle lock, then notify projections."""
        self._active = activated
        self._generation += 1
        release_error = self._safe_release(() if old is None else old.leases)
        if release_error:
            diagnostics.append(
                Diagnostic(
                    "OLD_LIFECYCLE_LEASE_RELEASE_FAILED",
                    "The new lifecycle is active, but an old lease could not be released.",
                    DiagnosticSeverity.WARNING,
                )
            )
        if self._active is None and self._safe_release(preparation_leases):
            diagnostics.append(
                Diagnostic(
                    "CLOSE_LIFECYCLE_LEASE_RELEASE_FAILED",
                    "The lifecycle closed, but its preparation lease could not be released.",
                    DiagnosticSeverity.WARNING,
                )
            )
        event = LifecycleEvent(
            "active-project-changed",
            self._generation,
            None if old is None else old.summary(),
            None if self._active is None else self._active.summary(),
        )
        diagnostics.extend(
            notify_committed_projection(
                self._event_publisher, event, "The lifecycle committed, but a projection callback failed."
            )
        )
        return OperationResult.completed(
            None if self._active is None else self._active.summary(),
            diagnostics=tuple(diagnostics),
            run_id=context.run_id,
        )

    def discard_prepared(self, token: str, context: RequestContext) -> OperationResult[None]:
        with self._lock:
            prepared = self._prepared.get(token)
            if prepared is None:
                return _failed(
                    "PREPARED_TRANSITION_INVALID",
                    "The prepared transition is unknown, expired, or already consumed.",
                    ErrorCategory.CONFLICT,
                    context,
                )
            if prepared.public["owner_id"] != context.owner_id:
                return _failed(
                    "PREPARED_TRANSITION_OWNER_MISMATCH",
                    "The prepared transition belongs to another owner.",
                    ErrorCategory.PERMISSION,
                    context,
                )
            self._prepared.pop(token)
            self._safe_release(prepared.leases)
            return OperationResult.completed(run_id=context.run_id)

    def save_active(
        self,
        context: RequestContext,
        *,
        expected_active_signature: ActiveSignature | EllipsisType = ...,
        expected_active_identity: tuple[str, str | None] | EllipsisType = ...,
        include_entry_delta: bool = False,
    ) -> OperationResult[dict[str, Any] | None]:
        with self._lock:
            active = self._active
            try:
                validate_save_target(active, expected_active_identity, expected_active_signature)
            except DomainError as exc:
                return OperationResult.failed(exc, run_id=context.run_id)
            if active is not None:
                checked = self._check_pending_variant_save(active, context)
                if checked is not None and not checked.is_success:
                    return checked
                active = self._active
            if active is None or (not active.dirty and not project_needs_encoding_defaults(active.project)):
                return active_save_result(active, context, include_entry_delta=include_entry_delta)
            if self._save_in_flight:
                return _failed(
                    "ACTIVE_SAVE_IN_PROGRESS", "A save is already in progress.", ErrorCategory.CONFLICT, context
                )
            save = LifecycleSave.capture(active)
            self._save_in_flight = True
        try:
            commit_lifecycle_change(self._unit_of_work, lambda transaction: transaction.stage_save(save))
        except Exception as exc:  # noqa: BLE001
            with self._lock:
                self._save_in_flight = False
            return _from_exception(exc, "ACTIVE_SAVE_FAILED", context)
        with self._lock:
            self._save_in_flight = False
            current = self._active
            if (
                current is not None
                and current.project_ref == active.project_ref
                and current.formal_variant_ref == active.formal_variant_ref
            ):
                previous = current.summary()
                saved = self._active = acknowledge_saved_changes(current, save)
                summary = saved.summary()
                if self._event_publisher is not None and summary != previous:
                    try:
                        self._event_publisher(
                            LifecycleEvent("active-project-saved", self._generation, previous, summary)
                        )
                    except Exception:
                        logging.getLogger(__name__).exception("The project saved, but its projection update failed")
            else:
                saved = acknowledge_saved_changes(active, save)
            return active_save_result(saved, context, save=save, include_entry_delta=include_entry_delta)

    def commit_active_variant(
        self,
        change_set: VariantChangeSet,
        context: RequestContext,
        *,
        expected_project_revision: int,
        commit_mutation: Callable[[Callable[[], None]], None] | None = None,
    ) -> OperationResult[dict[str, Any]]:
        """Commit one complete Variant change while holding the lifecycle lock."""

        with self._lock:
            active = self._active
            try:
                active = require_edit_target(
                    active, context, "A V2 Variant must be active before applying a project command."
                )
                validate_variant_edit(active, change_set, expected_project_revision)
            except DomainError as exc:
                return OperationResult.failed(exc, run_id=context.run_id)

            old_summary = active.summary()
            revision = active.variant.revision

            def publish() -> None:
                nonlocal revision
                revision = active.variant.commit(change_set, context)
                self._generation += 1

            try:
                publish_guarded(publish, commit_mutation)
            except Exception as exc:  # noqa: BLE001 - preserve the domain cause in OperationResult
                return _from_exception(exc, "ACTIVE_VARIANT_CHANGE_FAILED", context)

            diagnostics: list[Diagnostic] = []
            event = LifecycleEvent(
                "active-variant-updated",
                self._generation,
                old_summary,
                active.summary(),
            )
            diagnostics.extend(
                notify_committed_projection(
                    self._event_publisher, event, "The Variant command committed, but a projection callback failed."
                )
            )
            return OperationResult.completed(
                {
                    "project_id": active.project_ref.identity.value,
                    "project_revision": active.project.envelope.revision,
                    "variant_id": active.formal_variant_ref.identity.value,
                    "revision": revision,
                },
                diagnostics=tuple(diagnostics),
                run_id=context.run_id,
            )

    def commit_active_content(
        self,
        project,
        variant,
        context: RequestContext,
        *,
        expected_project_revision: int,
        expected_variant_revision: int,
        before_publish: Callable[[], None] | None = None,
        persisted: bool = False,
        expected_generation: int | None = None,
        commit_mutation: Callable[[Callable[[], None]], None] | None = None,
        missing_inputs: tuple[MissingProjectSourceInput, ...] | None = None,
        source_additions=(),
    ) -> OperationResult[dict[str, Any]]:
        """Atomically replace active Project and Variant working-copy snapshots."""

        with self._lock:
            if expected_generation is not None and expected_generation != self._generation:
                return _failed(
                    "SOURCE_UPDATE_STALE", "预览后工程状态已变化，请重新预览。", ErrorCategory.CONFLICT, context
                )
            active = self._active
            try:
                active = require_edit_target(
                    active, context, "A V2 Variant must be active before changing Project content."
                )
                validate_content_edit(active, project, variant, expected_project_revision, expected_variant_revision)
            except DomainError as exc:
                return OperationResult.failed(exc, run_id=context.run_id)

            if (
                project.envelope.revision != active.project.envelope.revision
                or variant.source_fingerprints != active.variant.snapshot().source_fingerprints
            ):
                checked = self._check_pending_variant_save(active, context)
                if checked is not None and not checked.is_success:
                    return checked
                if self._active is not active:
                    return _failed(
                        "SOURCE_UPDATE_STALE",
                        "已确认先前保存的下载成果；请按最新工程状态重试来源变更。",
                        ErrorCategory.CONFLICT,
                        context,
                    )
            if (
                project.envelope.revision == expected_project_revision
                and variant.revision == expected_variant_revision
                and not (persisted and active.dirty)
                and before_publish is None
                and (missing_inputs is None or missing_inputs == active.missing_inputs)
            ):
                try:
                    publish_guarded(lambda: None, commit_mutation)
                except Exception as exc:
                    return _from_exception(exc, "ACTIVE_CONTENT_CHANGE_FAILED", context)
                return OperationResult.completed(active.summary(), run_id=context.run_id)

            old = active
            try:
                candidate = build_content_candidate(
                    active,
                    project,
                    variant,
                    persisted=persisted,
                    missing_inputs=missing_inputs,
                    source_additions=source_additions,
                )
            except Exception as exc:  # noqa: BLE001
                return _from_exception(exc, "ACTIVE_CONTENT_CHANGE_FAILED", context)

            def publish() -> None:
                changes = changed_translation_keys(active.variant.snapshot().entries, variant.entries)
                if before_publish is not None:
                    before_publish()
                publish_alignment_epochs(active.variant, candidate.variant, changes=changes)
                self._active = candidate
                self._generation += 1

            try:
                publish_guarded(publish, commit_mutation)
            except Exception as exc:  # noqa: BLE001
                return _from_exception(exc, "ACTIVE_CONTENT_CHANGE_FAILED", context)

            return self._content_updated(old, context)

    def _content_updated(self, old: ActiveProject, context: RequestContext) -> OperationResult[dict[str, Any]]:
        assert self._active is not None
        diagnostics: list[Diagnostic] = []
        event = LifecycleEvent(
            "active-project-content-updated", self._generation, old.summary(), self._active.summary()
        )
        diagnostics.extend(
            notify_committed_projection(
                self._event_publisher, event, "The Project content command committed, but a projection callback failed."
            )
        )
        return OperationResult.completed(self._active.summary(), diagnostics=tuple(diagnostics), run_id=context.run_id)

    def commit_detached_content(self, project_ref, expected_generation: int, publish: Callable[[], None]) -> None:
        """Serialize an inactive Project mutation against activation and prepared transitions."""
        with self._lock:
            if expected_generation != self._generation or (
                self._active is not None and self._active.project_ref == project_ref
            ):
                raise DomainError(ErrorCategory.CONFLICT, "SOURCE_UPDATE_STALE", "预览后工程状态已变化，请重新预览。")
            publish()
            self._generation += 1

    def reconcile_variant_save(
        self,
        save: LifecycleSave,
        observed_revision: int,
        observed_entries,
        context: RequestContext,
        *,
        verify,
        commit_mutation,
    ) -> OperationResult[dict[str, Any]]:
        """Publish a previously committed save under the active-target and cancellation guards."""
        assert save.variant is not None
        with self._lock:
            active = self._active
            if active is None or active.formal_variant_ref != save.formal_variant_ref or active.variant is None:
                return _failed(
                    "ACTIVE_SAVE_TARGET_CHANGED", "已保存成果的原工程版本不再活动。", ErrorCategory.CONFLICT, context
                )
            if (
                active.persisted_variant_revision is not None
                and active.persisted_variant_revision >= save.variant.revision
                and active.persisted_project_revision >= save.project.envelope.revision
                and (
                    active.persisted_variant_revision != save.expected_persisted_revision
                    or active.persisted_project_revision != save.expected_persisted_project_revision
                )
            ):
                return OperationResult.completed(active.summary(), run_id=context.run_id)
            if self._save_in_flight or (
                active.persisted_project_revision != save.expected_persisted_project_revision
                or active.persisted_variant_revision != save.expected_persisted_revision
            ):
                return _failed(
                    "ACTIVE_SAVE_TARGET_CHANGED",
                    "当前工程版本的保存基准已变化，请重新打开后核对已保存成果。",
                    ErrorCategory.CONFLICT,
                    context,
                )

            def publish() -> None:
                verify()
                candidate = rebase_committed_variant_save(active, save, observed_revision, observed_entries)
                changes = reconciled_translation_keys(
                    active.variant.snapshot().entries, candidate.variant.snapshot().entries, observed_entries
                )
                publish_alignment_epochs(active.variant, candidate.variant, changes=changes)
                self._active = candidate
                self._generation += 1

            try:
                publish_guarded(publish, commit_mutation, denied_message="本次保存确认未获执行。")
            except Exception as exc:  # noqa: BLE001 - map verification and commit guard failures
                return _from_exception(exc, "ACTIVE_CONTENT_CHANGE_FAILED", context)
            return self._content_updated(active, context)

    def commit_project_update(
        self,
        project,
        expected_project_revision: int,
        context: RequestContext,
        *,
        expected_generation: int | None = None,
        require_clean: bool = False,
    ) -> OperationResult[dict[str, Any]]:
        """Atomically replace only the active Project document.

        Variant dirty state is intentionally preserved; changing remote metadata
        must not implicitly save or discard translation edits.
        """

        with self._lock:
            if expected_generation is not None and expected_generation != self._generation:
                return _failed(
                    "PROJECT_UPDATE_STALE", "预览后工程状态已变化，请重新预览。", ErrorCategory.CONFLICT, context
                )
            active = self._active
            try:
                validate_project_update(
                    active, project, context, expected_project_revision, require_clean=require_clean
                )
            except DomainError as exc:
                return OperationResult.failed(exc, run_id=context.run_id)

            update = LifecycleProjectUpdate(project, active.persisted_project_revision)
            try:
                commit_lifecycle_change(
                    self._unit_of_work, lambda transaction: transaction.stage_project_update(update)
                )
            except Exception as exc:  # noqa: BLE001 - rollback is part of the application contract
                return _from_exception(exc, "PROJECT_UPDATE_COMMIT_FAILED", context)

            old = active
            if active.variant is not None and active.persisted_variant_revision is not None:
                active.variant.rebase_project_revision(project.envelope.revision, active.persisted_variant_revision)
            self._active = replace(
                active,
                project=project,
                persisted_project_revision=project.envelope.revision,
            )
            self._generation += 1
            diagnostics: list[Diagnostic] = []
            event = LifecycleEvent(
                "active-project-updated",
                self._generation,
                old.summary(),
                self._active.summary(),
            )
            diagnostics.extend(
                notify_committed_projection(
                    self._event_publisher, event, "The Project update committed, but a projection callback failed."
                )
            )
            from .remote_binding import project_paratranz_binding

            binding = project_paratranz_binding(project)
            return OperationResult.completed(
                {
                    "project_id": self._active.project_ref.identity.value,
                    "project_revision": project.envelope.revision,
                    "paratranz_binding": None if binding is None else binding.to_dict(),
                },
                diagnostics=tuple(diagnostics),
                run_id=context.run_id,
            )

    def accept_project_deletion(
        self,
        project_ref,
        context: RequestContext,
    ) -> OperationResult[dict[str, Any]]:
        """Invalidate process state after the persistence aggregate was deleted.

        Persistence is the publication boundary for deletion. This method never
        writes the active pointer again and therefore cannot resurrect it.
        """

        with self._lock:
            old = self._active
            if old is None or old.project_ref != project_ref:
                return OperationResult.completed(
                    {"project_id": project_ref.identity.value, "active_removed": False},
                    run_id=context.run_id,
                )
            self._active = None
            self._generation += 1
            diagnostics: list[Diagnostic] = []
            if self._safe_release(old.leases):
                diagnostics.append(
                    Diagnostic(
                        "DELETED_PROJECT_LEASE_RELEASE_FAILED",
                        "The Project was deleted, but a lifecycle lease could not be released.",
                        DiagnosticSeverity.WARNING,
                    )
                )
            for prepared in self._prepared.values():
                self._safe_release(prepared.leases)
            self._prepared.clear()
            self._exports.clear()
            event = LifecycleEvent(
                "active-project-changed",
                self._generation,
                old.summary(),
                None,
            )
            diagnostics.extend(
                notify_committed_projection(
                    self._event_publisher, event, "The Project was deleted, but a projection callback failed."
                )
            )
            return OperationResult.completed(
                {"project_id": project_ref.identity.value, "active_removed": True},
                diagnostics=tuple(diagnostics),
                run_id=context.run_id,
            )

    def save_snapshot(self, name: str, context: RequestContext) -> OperationResult[dict[str, Any]]:
        with self._lock:
            active = self._active
            try:
                capture = LifecycleSnapshot.capture(name, active, context)
            except DomainError as exc:
                return OperationResult.failed(exc, run_id=context.run_id)
            generation = self._generation
            try:
                commit_lifecycle_change(self._unit_of_work, lambda transaction: transaction.stage_snapshot(capture))
            except Exception as exc:  # noqa: BLE001
                return _from_exception(exc, "SNAPSHOT_SAVE_FAILED", context)
            if self._generation != generation or self._active is not active:
                return _failed(
                    "SNAPSHOT_LIFECYCLE_CONFLICT",
                    "The active lifecycle changed while the snapshot was being saved.",
                    ErrorCategory.CONFLICT,
                    context,
                )
            return OperationResult.completed(capture.receipt(), run_id=context.run_id)

    def acquire_export_lease(self, context: RequestContext) -> OperationResult[dict[str, Any]]:
        with self._lock:
            return self._exports.acquire(self._active, self._generation, self._new_token, context)

    def validate_export_lease(self, token: str, context: RequestContext) -> OperationResult[dict[str, Any]]:
        with self._lock:
            return self._exports.consume(token, self._active, self._generation, context)

    def _new_token(self) -> str:
        token = self._token_factory()
        if not token or token in self._issued_tokens:
            raise RuntimeError("token factory returned an empty or duplicate token")
        self._issued_tokens.add(token)
        return token

    def _safe_release(self, leases: tuple[LifecycleLease, ...]) -> bool:
        return release_leases(self._leases, leases)


def _failed[T](
    code: str,
    message: str,
    category: ErrorCategory,
    context: RequestContext,
) -> OperationResult[T]:
    return OperationResult.failed(DomainError(category, code, message), run_id=context.run_id)


def _from_exception[T](exc: Exception, fallback_code: str, context: RequestContext) -> OperationResult[T]:
    if isinstance(exc, DomainError):
        error = exc
    else:
        logging.getLogger(__name__).error("Lifecycle operation failed (%s)", fallback_code, exc_info=exc)
        error = DomainError(
            ErrorCategory.INTERNAL,
            fallback_code,
            f"创建历史还原点失败：{exc}。工程译文未修改，可在此重试。"
            if fallback_code == "SNAPSHOT_SAVE_FAILED" and isinstance(exc, OSError)
            else "The lifecycle operation failed before its state could commit.",
            cause=exc,
        )
    return OperationResult.failed(error, run_id=context.run_id)


__all__ = ["ProjectLifecycleService"]
