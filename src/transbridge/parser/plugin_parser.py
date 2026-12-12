# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
from collections.abc import Callable
from dataclasses import replace
from io import BytesIO
import logging
from pathlib import Path

from sse_plugin_interface.flags import RecordFlags
from sse_plugin_interface.plugin import SSEPlugin

from transbridge.application.contracts import Diagnostic
from transbridge.config.text_encoding import (
    DEFAULT_READ_POLICY,
    DEFAULT_SOURCE_LANGUAGE,
    DEFAULT_TEXT_ENCODING,
    TextReadOptions,
    language_from_suffix,
)
from transbridge.converter.plugin_entry_conflicts import resolve_plugin_entry_conflicts
from transbridge.converter.plugin_entry_metadata import PLUGIN_STRING_TABLE
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.parser.plugin._field_locators import plugin_field_locators
from transbridge.parser.plugin.binary_io import PluginBinaryIO
from transbridge.parser.plugin.plugin_with_context import SSEPluginWithContext
from transbridge.parser.plugin.text_subrecords import PluginTextEncodingError
from transbridge.parser.strings_file import PluginStringsLookup


class PluginParser:
    """
    Bridges SSEPluginWithContext and TranslationEntry model.
    Converts raw plugin strings into structured translation entries.
    """

    def __init__(self):
        self._plugin: SSEPluginWithContext | None = None
        self._source_path: Path | None = None
        self._strings_lookup: PluginStringsLookup | None = None
        self.log = logging.getLogger("PluginParser")
        self.conflict_diagnostics: tuple[Diagnostic, ...] = ()
        self.conflict_skipped_count = 0
        self.empty_layout_slots: tuple[TranslationEntry, ...] = ()
        self.fallback_count = 0

    def parse_plugin(
        self,
        path: Path,
        progress_callback: Callable[[int, int, str], None] | None = None,
        *,
        language: str = DEFAULT_SOURCE_LANGUAGE,
        discover_sibling_strings: bool = True,
        raise_on_error: bool = False,
        captured_content: bytes | None = None,
        input_encoding: str = DEFAULT_TEXT_ENCODING,
        source_language: str | None = None,
        text_read_policy: str = DEFAULT_READ_POLICY,
    ) -> list[TranslationEntry]:
        """
        Parse a plugin file and return entries whose original contains non-whitespace text.

        Args:
            path: Path to .esp/.esm file.
            progress_callback: Optional callback(current, total, description) for progress updates.
            language: Language to look up for localized plugins (default: "english").
            discover_sibling_strings: Whether to inspect the plugin's sibling
                ``Strings`` directory (default: True for legacy compatibility).
            raise_on_error: Propagate file loading errors so interactive callers
                can distinguish failure from a valid plugin with no strings.
                Also require a complete TES4 header whose declared contents fit
                within the source file, before invoking the binary parser.
            captured_content: Parse these immutable plugin bytes instead of
                opening path. The path still identifies sibling string resources.
            input_encoding: Codec for inline display text and external Strings.

        Returns:
            List of TranslationEntry objects.
        """
        self._source_path = path
        self._plugin = None
        self._strings_lookup = None
        self.conflict_diagnostics = ()
        self.conflict_skipped_count = 0
        self.empty_layout_slots = ()
        self.fallback_count = 0
        self.log.info("Starting to parse plugin: %s", path)
        if source_language is None:
            source_language = language_from_suffix(language)
        options = TextReadOptions(input_encoding, source_language, text_read_policy)
        codec_options = options.as_options() if options != TextReadOptions() else {}

        try:
            if raise_on_error:
                if captured_content is not None:
                    header, file_size = captured_content[:24], len(captured_content)
                else:
                    with path.open("rb") as stream:
                        header = stream.read(24)
                        file_size = stream.seek(0, 2)
                if len(header) < 24 or header[:4] != b"TES4":
                    raise ValueError(f"Plugin is missing a complete TES4 header: {path}")
                if int.from_bytes(header[4:8], "little") > file_size - 24:
                    raise ValueError(f"Plugin TES4 header data exceeds the source file: {path}")
            self._plugin = (
                SSEPluginWithContext.from_stream(BytesIO(captured_content), path.name, **codec_options)
                if captured_content is not None
                else SSEPluginWithContext.from_file(path, **codec_options)
            )
        except Exception as e:
            self.log.error("Failed to parse plugin %s: %s", path, e)
            if raise_on_error or isinstance(e, PluginTextEncodingError):
                raise
            return []

        # Try to load external strings files for localised plugins (e.g. Skyrim.esm)
        discover_archive = True
        if discover_sibling_strings:
            if captured_content is not None:
                header = captured_content[:12]
            else:
                try:
                    with path.open("rb") as source:
                        header = source.read(12)
                except FileNotFoundError:
                    # Legacy callers may provide an already-loaded/mocked plugin.
                    header = b""
            if len(header) == 12 and header[:4] == b"TES4":
                discover_archive = bool(int.from_bytes(header[8:12], "little") & RecordFlags.Localized)
        strings_lookup = None
        if discover_sibling_strings:
            # Omitting even the default decoder would let the lookup infer it from the filename suffix.
            read_options = options.as_options()
            strings_lookup = (
                PluginStringsLookup.from_plugin(path, language=language, **read_options)
                if discover_archive
                else PluginStringsLookup.from_strings_dir(path.parent / "Strings", path.stem, language, **read_options)
            )
        self._strings_lookup = strings_lookup
        if strings_lookup:
            self.log.info("Loaded strings lookup with %d entries for %s", len(strings_lookup), path.name)

        strings_with_context = self._plugin.extract_strings_with_context(strings_lookup=strings_lookup)
        self._plugin.require_resolved_strings()
        if isinstance(self._plugin, PluginBinaryIO):
            self.fallback_count += self._plugin.fallback_count
        if isinstance(strings_lookup, PluginStringsLookup):
            self.fallback_count += strings_lookup.fallback_count
        if self.fallback_count:
            self.log.info("%s game text field(s) used a fallback encoding in %s", self.fallback_count, path.name)
        return self.create_entries(
            strings_with_context, progress_callback=progress_callback, strings_lookup=strings_lookup
        )

    def create_entries(self, strings_with_context, *, progress_callback=None, strings_lookup=None):
        """Return translatable rows, qualifying identities against every physical locator first."""
        items, conflicts = resolve_plugin_entry_conflicts(
            plugin_field_locators(strings_with_context, progress_callback=progress_callback)
        )
        # Conflicts between blank fields cannot discard a translatable row.
        self.conflict_diagnostics = tuple(
            conflict
            for conflict in conflicts
            if strings_with_context[dict(conflict.details)["record_index"]].string.strip()
        )
        self.conflict_skipped_count = len(self.conflict_diagnostics)
        if self.conflict_skipped_count:
            self.log.warning(
                "SOURCE_LOCATOR_CONFLICT: 插件 %s 中 %d 条定位与原文均相同的条目已跳过，保留 %d 条。",
                self._source_path,
                self.conflict_skipped_count,
                len(items),
            )
        entries = []
        gaps = []
        for entry in items:
            if entry.original.strip():
                if entry.string_id is not None and isinstance(strings_lookup, PluginStringsLookup):
                    hint = strings_lookup.source_table_hint(entry.string_id, entry.dsd_type.rsplit(" ", 1)[-1])
                    if hint is not None:
                        entry = replace(entry, metadata=(*entry.metadata, (PLUGIN_STRING_TABLE, hint)))
                entries.append(entry)
            else:
                gaps.append(entry)
        # Categorized exports reserve these physical slots when ordering dialogue blocks.
        self.empty_layout_slots = tuple(gaps)
        if gaps:
            self.log.info("Skipped %d empty strings (%.1f%%)", len(gaps), len(gaps) / len(items) * 100)
        return entries

    def get_plugin(self) -> SSEPlugin | None:
        """Get the underlying plugin object."""
        return self._plugin

    def get_strings_lookup(self) -> PluginStringsLookup | None:
        """
        Return the strings lookup loaded during the last parse_plugin() call.

        Returns None if the plugin is not localised or parse_plugin() has not
        been called yet.
        """
        return self._strings_lookup

    def get_source_path(self) -> Path | None:
        """Get the source file path."""
        return self._source_path
