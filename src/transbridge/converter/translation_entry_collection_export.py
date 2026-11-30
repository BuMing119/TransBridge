# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Write the shared ParaTranz classification to a local directory."""

from __future__ import annotations

from heapq import merge
from pathlib import Path

from transbridge.application.contracts import OperationOutcome, RequestContext
from transbridge.application.io import FormatId, ParatranzJsonAdapter, SourceDescriptor, WriteRequest
from transbridge.application.io.paratranz_classification import classify_selection
from transbridge.application.io.paratranz_context_order import PARATRANZ_CONTEXT_ORDER_METADATA
from transbridge.converter.plugin_entry_metadata import plugin_source_order
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.converter.translation_entry_collection import TranslationEntryCollection
from transbridge.parser.plugin.dialogue_order_evidence import DialogueOrderEvidence, read_dialogue_order_evidence
from transbridge.parser.plugin_parser import PluginParser


def export_parsed_plugin_to_categorized_json_files(
    parser: PluginParser,
    collection: TranslationEntryCollection,
    output_dir: str | Path,
    *,
    ensure_ascii: bool = False,
    indent: int = 2,
) -> None:
    """Use physical slots for stable export numbering, including gaps left by skipped fields."""
    plugin = parser.get_plugin()
    if plugin is None:
        raise ValueError("Plugin must be parsed before export")
    layout = (
        tuple(merge(collection, parser.empty_layout_slots, key=plugin_source_order))
        if parser.empty_layout_slots
        else None
    )
    export_to_categorized_json_files(
        collection,
        output_dir,
        ensure_ascii=ensure_ascii,
        indent=indent,
        dialogue_order=read_dialogue_order_evidence(plugin),
        classification_entries=layout,
    )


def export_to_categorized_json_files(
    collection: TranslationEntryCollection,
    output_dir: str | Path,
    *,
    ensure_ascii: bool = False,
    indent: int = 2,
    dialogue_order: DialogueOrderEvidence | None = None,
    classification_entries: tuple[TranslationEntry, ...] | None = None,
) -> None:
    """Export the same relative files as categorized upload, beneath ``output_dir``.

    Dialogue files live in ``任务/`` and prefer the matching QUST:FULL original
    name. Classification prepares display order once across the complete source;
    writing individual files must not reassign their order positions.
    """
    output_dir = Path(output_dir)
    entries = tuple(collection)
    complete = entries if classification_entries is None else classification_entries
    groups = classify_selection(entries, complete, dialogue_order=dialogue_order)
    output_dir.mkdir(parents=True, exist_ok=True)
    adapter = ParatranzJsonAdapter()
    for group in groups:
        file_path = output_dir / group.path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        result = adapter.write(
            WriteRequest(
                SourceDescriptor(str(file_path), file_path.name, media_type="application/json"),
                FormatId.JSON_PARATRANZ,
                group.entries,
                0,
                RequestContext("categorized-paratranz-export"),
                new_template=b"",
                options=(
                    ("ensure_ascii", ensure_ascii),
                    ("indent", indent),
                    ("context_source_order", True),
                    (
                        "context_order_values",
                        tuple(dict(e.metadata)[PARATRANZ_CONTEXT_ORDER_METADATA] for e in group.entries),
                    ),
                ),
            )
        )
        if result.outcome is not OperationOutcome.COMPLETED:
            messages = "; ".join(diagnostic.message for diagnostic in result.diagnostics)
            raise ValueError(messages or f"Unable to write ParaTranz JSON: {file_path}")
