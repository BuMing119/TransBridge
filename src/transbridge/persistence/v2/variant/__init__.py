# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Public persistence contracts for Variant snapshots, edits and materialization."""

from .aggregate import VariantAggregate, VariantChangeSet
from .materializer import FingerprintConflict, FingerprintMigrationPlan, MaterializationResult, VariantMaterializer
from .snapshot import SourceBaseline, SourceFingerprint, VariantEntryState, VariantSnapshot, collect_variant_snapshot

__all__ = [
    "FingerprintConflict",
    "FingerprintMigrationPlan",
    "MaterializationResult",
    "SourceBaseline",
    "SourceFingerprint",
    "VariantAggregate",
    "VariantChangeSet",
    "VariantEntryState",
    "VariantMaterializer",
    "VariantSnapshot",
    "collect_variant_snapshot",
]
