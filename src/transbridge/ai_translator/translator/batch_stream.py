# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Stage complete translations for one request until its response outcome is known."""

from __future__ import annotations

from collections.abc import Callable
import re

from ..stream_repetition import StreamRepetitionDetector
from ..translation_stream import TranslationStream


class RepetitionDetected(Exception):
    def __init__(self, entry_id: str | None = None):
        self.entry_id = entry_id


def max_consecutive_repeat(text: str) -> int:
    return max((len(match[0]) for match in re.finditer(r"(.|.{2}|.{3})\1*", text)), default=0)


def abnormal_translation(original: str, translation: str) -> bool:
    if not original or not translation:
        return False
    repeated = max_consecutive_repeat(translation)
    return repeated > 10 and repeated > max_consecutive_repeat(original)


def detect_repetition(buffer: str | list[str], max_orig_repeat: int = 0) -> tuple[bool, int]:
    return StreamRepetitionDetector(max_orig_repeat).feed("".join(buffer) if isinstance(buffer, list) else buffer)


def salvage_repetition_buffer(
    buffer: str | list[str], expected_keys: set[str], max_orig_repeat: int = 0
) -> dict[str, str]:
    text = "".join(buffer) if isinstance(buffer, list) else buffer
    abnormal, end = detect_repetition(text, max_orig_repeat)
    if not abnormal:
        return {}
    parser = TranslationStream()
    parser.feed(text[:end])
    return {key: value for key, value in parser.translations.items() if key in expected_keys}


class BatchTranslationStream:
    def __init__(
        self,
        originals: dict[str, str],
        *,
        repair_mode: bool,
        log: Callable[[str], None],
        stream: Callable[[str], None] | None,
    ) -> None:
        self._originals = originals
        self._repair_mode = repair_mode
        self._log = log
        self._stream = stream
        self._parser = TranslationStream()
        self._detector = StreamRepetitionDetector(max(map(max_consecutive_repeat, originals.values()), default=0))
        self.translations: dict[str, str] = {}

    def feed(self, chunk: str) -> None:
        if self._stream:
            self._stream(chunk)
        if not self._repair_mode:
            delta = self._parser.feed(chunk)
            for key in delta.invalidated:
                self.translations.pop(key, None)
            for key, text in delta.added.items():
                if key not in self._originals:
                    continue
                original = self._originals[key]
                if abnormal_translation(original, text):
                    raise RepetitionDetected(entry_id=key)
                original_preview = original[:60] + "…" if len(original) > 60 else original
                text_preview = text[:60] + "…" if len(text) > 60 else text
                self._log(f"{original_preview} -> {text_preview}")
                self.translations[key] = text
        if self._detector.feed(chunk)[0]:
            raise RepetitionDetected()
