# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Preserve pre-package request imports until the next breaking API release."""

from .translator.request import translation_request

__all__ = ["translation_request"]
