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

    def matches(self, form: str, *, case_sensitive: bool) -> bool:
        lower = form.lower()
        source, key = (self._text, form) if case_sensitive else (self._lower, lower)
        if key in source:
            return True
        without_article = _ARTICLE.sub("", lower)
        if without_article != lower and without_article in self._lower:
            return True
        return any(
            lower == source or lower.startswith(source + " ") or lower.endswith(" " + source)
            for source in self._reverse_candidates
        )
