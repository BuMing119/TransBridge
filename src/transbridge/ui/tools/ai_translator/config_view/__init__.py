# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""View facade and configuration adapters for the AI translator."""

from .autosave import ConfigAutosaveBinding
from .translator_view import AITranslatorView, AITranslatorViewCallbacks as AITranslatorViewCallbacks
from .window_config import WindowConfigView

__all__ = ["AITranslatorView", "ConfigAutosaveBinding", "WindowConfigView"]
