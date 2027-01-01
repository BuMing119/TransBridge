# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare entry replacements for authorized edits and legacy imports."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
import warnings

from transbridge.application.contracts import Diagnostic, RequestContext
from transbridge.application.io.identity import EntryKey, EntryRevision
from transbridge.application.io.mutation import ChangeSet, MutationResult, MutationStatus
from transbridge.converter.translation_entry import TranslationEntry


@dataclass(frozen=True)
class PreparedEntryPatches:
    entries: dict[str, TranslationEntry]
    changed: tuple[TranslationEntry, ...]


def normalize_legacy_upsert(
    entry: TranslationEntry, lookup: Callable[[str], list[TranslationEntry]]
) -> TranslationEntry:
    """Rebind only an unqualified legacy write with one unambiguous target."""
    if entry.identity.namespace.value != "legacy:v1" or entry.requires_original_match:
        return entry
    matches = lookup(entry.key)
    if len(matches) != 1:
        return entry
    existing = matches[0]
    if existing.identity == entry.identity or existing.requires_original_match:
        return entry
    warnings.warn(
        "Legacy collection.add() resolved a unique local key; use CollectionMutationPort.apply()",
        DeprecationWarning,
        stacklevel=3,
    )
    return replace(entry, entry_key=existing.identity, revision=existing.revision)


def prepare_import_replacement(existing: TranslationEntry, entry: TranslationEntry) -> TranslationEntry:
    """Advance the existing revision and inherit omitted identity metadata."""
    return replace(
        entry,
        revision=EntryRevision(max(existing.revision.value + 1, entry.revision.value)),
        external_refs=entry.external_refs or existing.external_refs,
        provenance=entry.provenance or existing.provenance,
        metadata=entry.metadata or existing.metadata,
    )


def prepare_entry_patches(
    entries: Mapping[str, TranslationEntry],
    previous_revision: EntryRevision,
    change_set: ChangeSet,
    context: RequestContext,
) -> PreparedEntryPatches | MutationResult:
    context_error = _validate_mutation_context(change_set, context)
    if context_error is not None:
        return MutationResult(
            MutationStatus.REJECTED,
            change_set.run_id,
            previous_revision,
            previous_revision,
            diagnostics=(context_error,),
        )

    projected = dict(entries)
    changed: list[TranslationEntry] = []
    expected_revisions = dict(change_set.expected_revisions)
    for patch in change_set.patches:
        storage_key = patch.entry_key.serialize()
        entry = projected.get(storage_key)
        if entry is None:
            return _mutation_conflict(
                change_set,
                previous_revision,
                "ENTRY_NOT_FOUND",
                "The entry does not exist in this collection.",
                patch.entry_key,
            )
        expected = expected_revisions[patch.entry_key]
        if entry.revision != expected:
            return _mutation_conflict(
                change_set,
                previous_revision,
                "ENTRY_REVISION_CONFLICT",
                "The entry revision changed before the ChangeSet was applied.",
                patch.entry_key,
            )
        missing_permissions = patch.missing_permissions(context.permissions)
        if missing_permissions:
            return MutationResult(
                MutationStatus.REJECTED,
                change_set.run_id,
                previous_revision,
                previous_revision,
                diagnostics=(
                    Diagnostic(
                        "ENTRY_FIELD_PERMISSION_DENIED",
                        "The trusted request context does not grant all requested entry fields.",
                        details=(
                            ("entry_key", patch.entry_key.serialize()),
                            ("missing_permissions", missing_permissions),
                        ),
                    ),
                ),
            )
        if entry.requires_original_match and patch.as_dict().get("original", entry.original) != entry.original:
            return _mutation_conflict(
                change_set,
                previous_revision,
                "ENTRY_ORIGINAL_IDENTITY_IMMUTABLE",
                "该词条使用原文定位，不能修改原文；请仅编辑译文。",
                patch.entry_key,
            )
        updated = replace(
            entry,
            **patch.as_dict(),
            revision=entry.revision.next(),
            provenance=(*entry.provenance, change_set.provenance),
        )
        projected[storage_key] = updated
        changed.append(updated)
    return PreparedEntryPatches(projected, tuple(changed))


def _validate_mutation_context(change_set: ChangeSet, context: RequestContext) -> Diagnostic | None:
    if context.run_id != change_set.run_id:
        return Diagnostic(
            "CHANGESET_RUN_CONTEXT_MISMATCH",
            "The ChangeSet run_id must match the trusted request context.",
        )
    if context.owner_id != change_set.provenance.actor:
        return Diagnostic(
            "CHANGESET_ACTOR_CONTEXT_MISMATCH",
            "The provenance actor must match the trusted request owner.",
        )
    return None


def _mutation_conflict(
    change_set: ChangeSet,
    revision: EntryRevision,
    code: str,
    message: str,
    entry_key: EntryKey,
) -> MutationResult:
    return MutationResult(
        MutationStatus.CONFLICT,
        change_set.run_id,
        revision,
        revision,
        diagnostics=(Diagnostic(code, message, details=(("entry_key", entry_key.serialize()),)),),
    )
