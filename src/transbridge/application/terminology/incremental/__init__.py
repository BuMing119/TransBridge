# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Content-keyed incremental terminology builds with full-result equivalence."""

from ..identity import RelationComponentDigest
from ..incremental_cache_codec import (
    BUILD_CACHE_SCHEMA,
    EXTRACTION_CACHE_SCHEMA as EXTRACTION_CACHE_SCHEMA,
    PARSE_CACHE_SCHEMA as PARSE_CACHE_SCHEMA,
)
from .builder import (
    CacheEntryPort as CacheEntryPort,
    IncrementalBuildOutcome,
    IncrementalCachePort,
    IncrementalTerminologyBuilder,
)
from .keys import (
    COMPONENT_VARIANT_SCHEMA as COMPONENT_VARIANT_SCHEMA,
    EXTRACTION_KEY_SCHEMA,
    PARSE_KEY_SCHEMA,
    RELATION_COMPONENT_SCHEMA as RELATION_COMPONENT_SCHEMA,
    parse_content_key,
)
from .planner import BuildReuseDecision, IncrementalBuildPlanner, RecomputePlan

__all__ = [
    "BUILD_CACHE_SCHEMA",
    "BuildReuseDecision",
    "EXTRACTION_KEY_SCHEMA",
    "IncrementalBuildOutcome",
    "IncrementalBuildPlanner",
    "IncrementalCachePort",
    "IncrementalTerminologyBuilder",
    "PARSE_KEY_SCHEMA",
    "RecomputePlan",
    "RelationComponentDigest",
    "parse_content_key",
]
