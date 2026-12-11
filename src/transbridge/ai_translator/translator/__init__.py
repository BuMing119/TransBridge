# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Public entry points for the automatic translation pipeline."""

from ..stream_repetition import StreamRepetitionDetector
from ..translation_stream import TranslationStream
from .auto_translator import AutoTranslator
from .config import TranslatorConfig
from .result import TranslationResult

__all__ = [
    "AutoTranslator",
    "TranslatorConfig",
    "TranslationResult",
    "TranslationStream",
    "StreamRepetitionDetector",
]
