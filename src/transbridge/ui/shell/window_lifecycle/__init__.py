# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Main-window persistence, autosave and asynchronous close ownership."""

from .auto_save import AutoSaveManager
from .lifecycle import WindowLifecycle

__all__ = ["AutoSaveManager", "WindowLifecycle"]
