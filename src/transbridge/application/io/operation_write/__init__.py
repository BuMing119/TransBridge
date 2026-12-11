# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Hydration-safe write planning and TaskRuntime guarded publication."""

from .plan import (
    FrozenWriteEntryProjection,
    HydratedWriteDraft,
    HydratedWritePreflight,
    WriteEntryProjectionSource,
    WritePreflightCheck,
)
from .preflight import HydratedWritePreflightService
from .publication_result import operation_result
from .workload import HydratedWriteWorkload
from .write_input import translation_entries

__all__ = [
    "HydratedWriteDraft",
    "WritePreflightCheck",
    "FrozenWriteEntryProjection",
    "WriteEntryProjectionSource",
    "HydratedWritePreflight",
    "HydratedWritePreflightService",
    "HydratedWriteWorkload",
    "translation_entries",
    "operation_result",
]

# Keep legacy hook imports until integrations have moved to the public conversion functions.
_translation_entries = translation_entries
_operation_result = operation_result
