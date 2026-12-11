# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reconcile stored source fingerprints and restore a Variant from current baselines."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from transbridge.application.contracts import Diagnostic, DiagnosticSeverity, RequestContext
from transbridge.application.io.identity import EntryKey, SourceNamespace

from .aggregate import VariantAggregate, VariantChangeSet
from .snapshot import SourceBaseline, VariantSnapshot


@dataclass(frozen=True, slots=True)
class FingerprintConflict:
    namespace: SourceNamespace
    stored_sha256: str | None
    current_sha256: str | None


@dataclass(frozen=True, slots=True)
class FingerprintMigrationPlan:
    conflicts: tuple[FingerprintConflict, ...]
    action: str = "reconcile source identity and explicitly remap EntryKeys"


@dataclass(frozen=True, slots=True)
class MaterializationResult:
    committed: bool
    revision: int
    diagnostics: tuple[Diagnostic, ...] = ()
    migration_plan: FingerprintMigrationPlan | None = None


class VariantMaterializer:
    def materialize(
        self,
        snapshot: VariantSnapshot,
        baselines: Iterable[SourceBaseline],
        aggregate: VariantAggregate,
        context: RequestContext,
        *,
        before_commit: Callable[[VariantChangeSet], None] | None = None,
    ) -> MaterializationResult:
        baseline_map = _baseline_map(baselines)
        stored = {item.namespace: item for item in snapshot.source_fingerprints}
        current = {namespace: baseline.fingerprint for namespace, baseline in baseline_map.items()}
        diagnostics: list[Diagnostic] = []
        conflicts: list[FingerprintConflict] = []

        for namespace in sorted(set(stored) | set(current)):
            old = stored.get(namespace)
            new = current.get(namespace)
            if old is None:
                diagnostics.append(
                    _warning("VARIANT_SOURCE_ADDED", "A source was added; baseline state was used.", namespace)
                )
            elif new is None:
                diagnostics.append(
                    _warning("VARIANT_SOURCE_REMOVED", "A stored source is no longer present.", namespace)
                )
            elif old.sha256 != new.sha256 or old.sha256 is None:
                conflicts.append(FingerprintConflict(namespace, old.sha256, new.sha256))

        if conflicts:
            diagnostics.append(
                Diagnostic(
                    "VARIANT_SOURCE_FINGERPRINT_CONFLICT",
                    "Source fingerprints changed; local-key overwrite was refused.",
                    details=(("count", len(conflicts)),),
                )
            )
            return MaterializationResult(
                False,
                aggregate.revision,
                tuple(diagnostics),
                FingerprintMigrationPlan(tuple(conflicts)),
            )

        baseline_entries = {
            namespace: {entry.entry_key: entry for entry in baseline.entries}
            for namespace, baseline in baseline_map.items()
        }
        desired = {entry_key: entry for entries in baseline_entries.values() for entry_key, entry in entries.items()}
        for entry in snapshot.entries:
            source_entries = baseline_entries.get(entry.entry_key.namespace)
            if source_entries is None:
                continue
            baseline_entry = source_entries.get(entry.entry_key)
            if baseline_entry is None:
                diagnostics.append(
                    _warning(
                        "VARIANT_ENTRY_REMOVED",
                        "A stored EntryKey is absent from the current source.",
                        entry.entry_key.namespace,
                        entry.entry_key,
                    )
                )
                continue
            desired[entry.entry_key] = baseline_entry if entry.tombstone else entry

        if not snapshot.entries:
            diagnostics.append(
                Diagnostic(
                    "VARIANT_EMPTY_BASELINE_RESTORED",
                    "The empty Variant restored every source baseline.",
                    DiagnosticSeverity.INFO,
                )
            )

        run_id = context.run_id or ""
        change_set = VariantChangeSet(
            snapshot.ref,
            aggregate.revision,
            tuple(current.values()),
            tuple(desired.values()),
            snapshot.label_library,
            run_id,
        )
        try:
            revision = aggregate.commit(change_set, context, before_commit=before_commit)
        except Exception as exc:
            diagnostics.append(
                Diagnostic(
                    "VARIANT_CHANGESET_FAILED",
                    "Variant materialization failed before commit.",
                    details=(("exception_type", type(exc).__name__),),
                )
            )
            return MaterializationResult(False, aggregate.revision, tuple(diagnostics))
        return MaterializationResult(True, revision, tuple(diagnostics))


def _baseline_map(baselines: Iterable[SourceBaseline]) -> dict[SourceNamespace, SourceBaseline]:
    result: dict[SourceNamespace, SourceBaseline] = {}
    for baseline in baselines:
        namespace = baseline.fingerprint.namespace
        if namespace in result:
            raise ValueError("duplicate source baseline namespace")
        result[namespace] = baseline
    return result


def _warning(code: str, message: str, namespace: SourceNamespace, key: EntryKey | None = None) -> Diagnostic:
    details: tuple[tuple[str, Any], ...] = (("namespace", namespace.value),)
    if key is not None:
        details += (("entry_key", key.serialize()),)
    return Diagnostic(code, message, DiagnosticSeverity.WARNING, details=details)
