# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

import logging
from pathlib import Path

from transbridge.config.text_encoding import (
    DEFAULT_READ_POLICY,
    DEFAULT_TEXT_ENCODING,
    TextReadOptions,
    language_from_suffix,
)
from transbridge.parser.localized_resources import (
    BASE_GAME_PLUGINS,
    LocalizedResource,
    capture_plugin_resources,
    capture_strings_directory,
)

from .plugin_writer import PluginStringsWriter
from .strings_file import SkyrimStringsFile

log = logging.getLogger("SkyrimStringsFile")


class PluginStringsLookup:
    """
    Aggregates all three strings files for a single plugin and provides
    a unified lookup interface.

    Discovery order:
    1. Loose files in ``<plugin_dir>/Strings/<stem>_<lang>.*``
    2. BSA archives in ``<plugin_dir>/`` that contain matching strings files

    Usage::

        lookup = PluginStringsLookup.from_plugin(Path("Data/Skyrim.esm"))
        if lookup:
            text = lookup.get(0x0001A3A5)
    """

    _BASE_GAME_PLUGINS = BASE_GAME_PLUGINS

    def __init__(
        self,
        merged: dict[int, str],
        resources: tuple[LocalizedResource, ...] = (),
        *,
        tables: dict[str, dict[int, str]] | None = None,
        fallback_count: int = 0,
    ) -> None:
        self._merged = merged
        self._resources = tuple(resources)
        self._tables = {} if tables is None else tables
        self.fallback_count = fallback_count
        seen, duplicates = set(), set()
        for table in self._tables.values():
            duplicates.update(seen.intersection(table))
            seen.update(table)
        self._variant_duplicates = frozenset(duplicates)

    @property
    def resources(self) -> tuple[LocalizedResource, ...]:
        """The exact original templates used to build this lookup, in type order."""
        return self._resources

    @classmethod
    def from_tables(
        cls,
        tables: dict[str, dict[int, str]],
        *,
        resources: tuple[LocalizedResource, ...] = (),
        fallback_count: int = 0,
    ) -> "PluginStringsLookup | None":
        """Keep typed tables and build the legacy numeric view in discovery order."""
        merged: dict[int, str] = {}
        for table in tables.values():
            merged.update(table)
        if not merged:
            return None
        log.info("PluginStringsLookup ready: %s total strings", len(merged))
        return cls(merged, resources, tables=tables, fallback_count=fallback_count)

    @classmethod
    def from_strings_dir(
        cls,
        strings_dir: Path,
        plugin_stem: str,
        language: str = "english",
        *,
        input_encoding: str = DEFAULT_TEXT_ENCODING,
        source_language: str | None = None,
        text_read_policy: str = DEFAULT_READ_POLICY,
    ) -> "PluginStringsLookup | None":
        """
        从指定的 Strings 目录加载指定语言的 strings 文件，不依赖 plugin_path 推断目录。

        寻找 <strings_dir>/<plugin_stem>_<Language>.{strings,dlstrings,ilstrings}

        Args:
            strings_dir: 包含 strings 文件的目录（通常叫 Strings/）。
            plugin_stem: 插件名不含扩展名，如 "Skyrim" 或 "MyMod"。
            language: 语言标签，如 "chinese"、"english"（默认 "english"）。

        Returns:
            PluginStringsLookup if at least one strings file was found, otherwise None.
        """
        resources = capture_strings_directory(strings_dir, plugin_stem, language)
        if source_language is None:
            source_language = language_from_suffix(language)
        options = TextReadOptions(input_encoding, source_language, text_read_policy)
        return cls._from_resources(resources, options)

    @classmethod
    def from_plugin(
        cls,
        plugin_path: Path,
        language: str = "english",
        *,
        input_encoding: str = DEFAULT_TEXT_ENCODING,
        source_language: str | None = None,
        text_read_policy: str = DEFAULT_READ_POLICY,
    ) -> "PluginStringsLookup | None":
        """
        Auto-discover and load all strings files for the given plugin.

        Searches loose files first, then falls back to BSA archives.

        Args:
            plugin_path: Path to the .esp/.esm file.
            language: Language suffix to look for (default: "english").

        Returns:
            PluginStringsLookup if at least one strings file was found,
            otherwise None.
        """
        resources = capture_plugin_resources(plugin_path, language, base_game_plugins=cls._BASE_GAME_PLUGINS)
        if source_language is None:
            source_language = language_from_suffix(language)
        options = TextReadOptions(input_encoding, source_language, text_read_policy)
        return cls._from_resources(resources, options)

    @classmethod
    def _from_resources(
        cls, resources: tuple[LocalizedResource, ...], options: TextReadOptions
    ) -> "PluginStringsLookup | None":
        tables = {}
        fallback_count = 0
        for resource in resources:
            source = (
                str(resource.source_path)
                if resource.member_path is None
                else f"{resource.source_path}/{resource.member_path}"
            )
            try:
                strings = SkyrimStringsFile.from_bytes(
                    resource.content, resource.suffix, source=source, _legacy_linked=True, **options.as_options()
                )
            except ValueError as exc:
                log.warning("Failed to parse localized resource %s: %s", source, exc)
                raise
            tables[resource.suffix] = strings._strings
            fallback_count += strings.fallback_count
            log.info("Loaded %s strings from %s", len(strings), source)
        return cls.from_tables(tables, resources=resources, fallback_count=fallback_count)

    def get(self, string_id: int) -> str | None:
        """
        Return the localised string for the given integer ID.

        Args:
            string_id: The UInt32 string index stored in the plugin record.

        Returns:
            The string text, or None if the ID is not present in any file.
        """
        return self._merged.get(string_id)

    @staticmethod
    def table_for_type(subrecord_type: str | None) -> str | None:
        """Use the same field routing for plugin reads, imports and writes."""
        return PluginStringsWriter._ext_for(subrecord_type) if subrecord_type else None

    def source_table_hint(self, string_id: int, subrecord_type: str) -> tuple[str, bool] | None:
        """Retain exceptional source routing even if only one reference survives project extraction."""
        expected = self.table_for_type(subrecord_type)
        if expected is None:
            return None
        if string_id in self._variant_duplicates:
            return expected, True
        if string_id in self._tables.get(expected, {}):
            return None
        # A unique ID can legitimately be referenced by fields normally routed to different tables.
        for suffix, table in self._tables.items():
            if string_id in table:
                return suffix, False
        return None

    def get_for_table(self, string_id: int, suffix: str | None, *, source_shared: bool = False) -> str | None:
        """Only fall back to a numeric lookup when neither side has a collision."""
        if not source_shared and string_id not in self._variant_duplicates:
            return self.get(string_id)
        if not suffix:
            return None
        return self._tables.get(suffix, {}).get(string_id)

    def get_for_type(self, string_id: int, subrecord_type: str | None) -> str | None:
        """Resolve variant collisions through the existing subrecord routing policy."""
        return self.get_for_table(string_id, self.table_for_type(subrecord_type))

    def create_writer(self) -> "PluginStringsWriter":
        """Seed a complete write from the same decoded variant tables."""
        return PluginStringsWriter(self._tables)

    def __len__(self) -> int:
        return len(self._merged)

    def __bool__(self) -> bool:
        return bool(self._merged)

    def __repr__(self) -> str:
        return f"PluginStringsLookup({len(self)} entries)"
