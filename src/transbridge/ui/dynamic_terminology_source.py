# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Desktop compatibility imports for the shared terminology source."""

from transbridge.application.translation.dynamic_terminology_source import (
    DynamicTerminologySource,
    dynamic_terminology_source,
    load_source_term_database,
)

__all__ = ["DynamicTerminologySource", "dynamic_terminology_source", "load_source_term_database"]
