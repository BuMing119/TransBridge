# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Preserve pre-package reuse imports until the next breaking API release."""

from .translator.reuse import TranslationReuseResult, admit_translation_reuse, select_translation_reuse

__all__ = ["TranslationReuseResult", "admit_translation_reuse", "select_translation_reuse"]
