# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

import logging
from pathlib import Path

from transbridge.config.text_encoding import (
    DEFAULT_READ_POLICY,
    DEFAULT_SOURCE_LANGUAGE,
    DEFAULT_TEXT_ENCODING,
    TextReadOptions,
)
from transbridge.parser.localized_string_records import parse_records

log = logging.getLogger("SkyrimStringsFile")


class SkyrimStringsFile:
    """
    Reads a single Skyrim strings file (.strings, .dlstrings, or .ilstrings).
    """

    def __init__(self, strings: dict[int, str], source: str = "", *, fallback_count: int = 0) -> None:
        self._strings = strings
        self._source = source
        self.fallback_count = fallback_count

    @classmethod
    def from_file(
        cls,
        path: Path,
        *,
        input_encoding: str = DEFAULT_TEXT_ENCODING,
        source_language: str = DEFAULT_SOURCE_LANGUAGE,
        text_read_policy: str = DEFAULT_READ_POLICY,
    ) -> "SkyrimStringsFile":
        """
        Load a strings file from disk.

        Args:
            path: Path to .strings, .dlstrings, or .ilstrings file.

        Returns:
            SkyrimStringsFile instance.

        Raises:
            FileNotFoundError: If the file does not exist.
            ValueError: If the file header is malformed.
        """
        data = path.read_bytes()
        return cls.from_bytes(
            data,
            path.suffix,
            source=str(path),
            input_encoding=input_encoding,
            source_language=source_language,
            text_read_policy=text_read_policy,
        )

    @classmethod
    def from_bytes(
        cls,
        data: bytes,
        ext: str,
        source: str = "",
        *,
        input_encoding: str = DEFAULT_TEXT_ENCODING,
        source_language: str = DEFAULT_SOURCE_LANGUAGE,
        text_read_policy: str = DEFAULT_READ_POLICY,
        _legacy_linked: bool = False,
    ) -> "SkyrimStringsFile":
        """
        Parse a strings file from raw bytes (e.g. extracted from a BSA).

        Args:
            data: Raw file bytes.
            ext: File extension including dot, e.g. ``".strings"``.
            source: Optional label for log messages.
            input_encoding: Codec used to decode every string payload.

        Returns:
            SkyrimStringsFile instance.
        """
        length_prefixed = ext.lower() in {".dlstrings", ".ilstrings"}
        options = TextReadOptions(input_encoding, source_language, text_read_policy)
        try:
            records = parse_records(data, length_prefixed, read_options=options, legacy_linked=_legacy_linked)
        except ValueError as exc:
            raise ValueError(f"{source or ext}: {exc}") from exc
        strings = {record.string_id: record.text for record in records}
        log.debug(f"Parsed {len(strings)} strings from {source or ext}")
        return cls(strings, source=source, fallback_count=sum(record.used_fallback(options) for record in records))

    def get(self, string_id: int) -> str | None:
        """Return the string for the given ID, or None if not found."""
        return self._strings.get(string_id)

    def __len__(self) -> int:
        return len(self._strings)

    def __repr__(self) -> str:
        return f"SkyrimStringsFile({self._source!r}, {len(self)} entries)"
