# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Safe ZIP/7z/RAR inspection and extraction behind one policy boundary."""

from .contract import (
    ArchiveCancelledError,
    ArchiveCapabilityError,
    ArchiveExtractionError,
    ArchiveInspector,
    CancellationSignal,
    ExtractionResult,
)
from .extractor import ArchiveExtractor, _find_unrar, extract, inspect_archive
from .inspector import LibraryArchiveInspector
from .packing import pack

__all__ = [
    "CancellationSignal",
    "ArchiveInspector",
    "ExtractionResult",
    "ArchiveCapabilityError",
    "ArchiveExtractionError",
    "ArchiveCancelledError",
    "LibraryArchiveInspector",
    "ArchiveExtractor",
    "inspect_archive",
    "extract",
    "pack",
    "_find_unrar",
]
