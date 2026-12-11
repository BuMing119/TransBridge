# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

import logging
from pathlib import Path

from transbridge.config.text_encoding import DEFAULT_TEXT_ENCODING

from .strings_writer import SkyrimStringsWriter

log = logging.getLogger("SkyrimStringsFile")

# Canonical writer routing, also reused by typed lookups when numeric IDs overlap.
_STRINGS_SUBTYPES: frozenset[str] = frozenset({"FULL", "SHRT"})

_DLSTRINGS_SUBTYPES: frozenset[str] = frozenset({
    "DESC",
    "CNAM",
    "NNAM",
    "DNAM",
    "RNAM",
    "ONAM",
    "TNAM",
    "INAM",
    "ANAM",
    "BNAM",
    "ENAM",
    "GNAM",
    "ZNAM",
})

_ILSTRINGS_SUBTYPES: frozenset[str] = frozenset({"NAM1", "NAM2", "NAM3", "NAM4"})


class PluginStringsWriter:
    """
    Collects translated strings (with subrecord-type routing) and writes them
    out as the three strings files a localised plugin expects.

    Usage::

        writer = PluginStringsWriter()
        writer.add(0x00012345, "你好，世界", "FULL")     # → Plugin_English.strings
        writer.add(0x00012346, "这是描述文本", "DESC")   # → Plugin_English.dlstrings
        writer.add(0x00012347, "对话文本", "NAM1")       # → Plugin_English.ilstrings
        paths = writer.write(Path("Data"), "MyMod")
    """

    def __init__(self, tables: dict[str, dict[int, str]] | None = None) -> None:
        self._by_ext: dict[str, dict[int, str]] = {
            ".strings": {},
            ".dlstrings": {},
            ".ilstrings": {},
        }
        self._source_tables = {} if tables is None else tables
        self._by_ext.update((ext, contents.copy()) for ext, contents in self._source_tables.items())

    @staticmethod
    def _ext_for(subrecord_type: str) -> str:
        """Return the file extension for a given subrecord type."""
        if subrecord_type in _STRINGS_SUBTYPES:
            return ".strings"
        if subrecord_type in _ILSTRINGS_SUBTYPES:
            return ".ilstrings"
        return ".dlstrings"

    def add(self, string_id: int, text: str, subrecord_type: str) -> None:
        """
        Register a translated string.

        Args:
            string_id: The UInt32 string index stored in the plugin record.
            text: Translated text.
            subrecord_type: Subrecord type (e.g. "FULL", "DESC", "NAM1") used
                to determine which strings file the entry belongs to.
        """
        ext = PluginStringsWriter._ext_for(subrecord_type)
        containing = [suffix for suffix, values in self._source_tables.items() if string_id in values]
        if len(containing) == 1:
            ext = containing[0]
        self._by_ext[ext][string_id] = text

    def write(
        self,
        output_dir: Path,
        plugin_stem: str,
        language: str = "english",
        *,
        output_encoding: str = DEFAULT_TEXT_ENCODING,
    ) -> list[Path]:
        """
        Write all three strings files (only those with content are created).

        Files are written to ``output_dir/Strings/<plugin_stem>_<Language>.*``.

        Args:
            output_dir: Parent directory (usually the game's ``Data`` folder or
                the folder that contains the translated ``.esp``).
            plugin_stem: Plugin filename without extension (e.g. "Skyrim").
            language: Language label used in the filename (default: "english").

        Returns:
            List of paths that were actually written.
        """
        prefix = f"{plugin_stem}_{language.capitalize()}"
        # Encode every table before creating any output files.
        payloads = {
            ext: SkyrimStringsWriter.to_bytes(strings, ext != ".strings", output_encoding=output_encoding)
            for ext, strings in self._by_ext.items()
        }
        strings_dir = output_dir / "Strings"
        strings_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for ext, data in payloads.items():
            strings = self._by_ext[ext]
            path = strings_dir / f"{prefix}{ext}"
            path.write_bytes(data)
            if strings:
                log.info(f"Wrote {len(strings)} strings to {path.name}")
            else:
                log.info(f"Wrote empty strings file: {path.name}")
            written.append(path)

        return written

    def __len__(self) -> int:
        return sum(len(v) for v in self._by_ext.values())

    def __bool__(self) -> bool:
        return any(self._by_ext.values())
