# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reuse a confirmed plugin's parsed source only within one publication."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from transbridge.config.text_encoding import DEFAULT_SOURCE_LANGUAGE
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.parser.plugin_parser import PluginParser
from transbridge.writer.plugin_source import capture_plugin_write_source

from .contracts import SourceSnapshot
from .plugin_localized_sources import snapshot_localized_sources, strings_suffix
from .text_source_options import snapshot_read_options


@dataclass(slots=True)
class PreparedPluginSource:
    snapshot: SourceSnapshot
    parser: PluginParser | None
    entries: tuple[TranslationEntry, ...]
    physical_entries: tuple[TranslationEntry, ...]


@dataclass(slots=True)
class _PublicationSources:
    sources: dict[int, PreparedPluginSource] = field(default_factory=dict)
    rendered: set[int] = field(default_factory=set)


_publication: ContextVar[_PublicationSources | None] = ContextVar("plugin_publication_sources", default=None)


@contextmanager
def plugin_source_scope():
    """Each call/retry owns its sources; nesting and concurrent writes are isolated."""
    token = _publication.set(_PublicationSources())
    try:
        yield
    finally:
        _publication.reset(token)


def retire_plugin_parsers() -> None:
    """Keep original positions without overlapping two large decoded plugins."""
    publication = _publication.get()
    if publication is not None:
        for prepared in publication.sources.values():
            prepared.parser = None


def prepared_plugin_source(snapshot: SourceSnapshot, *, for_write: bool = False) -> PreparedPluginSource:
    key = id(snapshot)
    publication = _publication.get()
    if publication is not None and for_write:
        # A renderer may retry within the same publication. Never hand it an
        # already-mutated library instance, even when its inputs are unchanged.
        cached = publication.sources.get(key)
        if key in publication.rendered or (cached is not None and cached.parser is None):
            publication.sources.pop(key, None)
        publication.rendered.add(key)
    if publication is not None and key in publication.sources:
        return publication.sources[key]
    parser, entries = parse_plugin_snapshot(snapshot)
    plugin = parser.get_plugin()
    if plugin is None:
        raise ValueError("plugin parser did not produce a source plugin")
    # Capture all physical positions, including conflict-skipped and empty ones,
    # before the writer can mutate inline subrecords of this library instance.
    physical = tuple(entry for entry, _subrecord in capture_plugin_write_source(plugin, parser.get_strings_lookup()))
    prepared = PreparedPluginSource(snapshot, parser, tuple(entries), physical)
    if publication is not None:
        publication.sources[key] = prepared
    return prepared


def parse_plugin_snapshot(snapshot: SourceSnapshot):
    """The parser sees only materialized snapshot bytes, never mutable source paths."""
    if snapshot.content is None:
        raise ValueError("plugin writing requires captured source bytes")
    read_options = snapshot_read_options(snapshot)
    language = str(dict(snapshot.metadata).get("localized_language", DEFAULT_SOURCE_LANGUAGE))
    with TemporaryDirectory(prefix="transbridge-plugin-snapshot-") as directory:
        source = Path(directory) / Path(snapshot.source.uri).name
        source.write_bytes(snapshot.content)
        sources = snapshot_localized_sources(snapshot)
        if sources:
            strings = source.parent / "Strings"
            strings.mkdir()
            for localized_snapshot, _entries in sources:
                if localized_snapshot.content is None:
                    raise ValueError("localized writing requires captured source bytes")
                suffix = strings_suffix(localized_snapshot.format_id)
                (strings / f"{source.stem}_{language.capitalize()}{suffix}").write_bytes(localized_snapshot.content)
        parser = PluginParser()
        entries = parser.parse_plugin(
            source,
            language=language,
            discover_sibling_strings=bool(sources),
            raise_on_error=True,
            **read_options,
        )
        return parser, entries
