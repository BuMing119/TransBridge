# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One current schema per entity. Session records have no migration chain."""

from .ids import EntityKind
from .models import SCHEMA_VERSION

SESSION_SCHEMA_VERSION = 7


def schema_version_for(kind: EntityKind) -> int:
    return SESSION_SCHEMA_VERSION if kind is EntityKind.SESSION else SCHEMA_VERSION
