# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Literal recall of optional terminology hints for one source text or a translation batch."""

from collections.abc import Sequence
import re

_ARTICLE = re.compile(r"^(?:the|a|an)\s+", re.IGNORECASE)


class LiteralTermRecall:
    def __init__(self, originals: Sequence[str]):
        self._text = "\n".join(originals)
        self._lower = self._text.lower()
        self._reverse_candidates = tuple(original.lower() for original in originals if len(original) >= 4)
        self._reverse_prefixes = tuple(source + " " for source in self._reverse_candidates)
        self._reverse_suffixes = tuple(" " + source for source in self._reverse_candidates)

    def matches(self, form: str, *, case_sensitive: bool) -> bool:
        lower = form.lower()
        source, key = (self._text, form) if case_sensitive else (self._lower, lower)
        if key in source:
            return True
        without_article = _ARTICLE.sub("", lower)
        if without_article != lower and without_article in self._lower:
            return True
        return (
            lower in self._reverse_candidates
            or lower.startswith(self._reverse_prefixes)
            or lower.endswith(self._reverse_suffixes)
        )
