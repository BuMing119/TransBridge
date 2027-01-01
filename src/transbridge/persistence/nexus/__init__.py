# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Local Nexus Mods storage. Importing it creates no database."""

from .release_store import ReleaseStore

__all__ = ["ReleaseStore"]
