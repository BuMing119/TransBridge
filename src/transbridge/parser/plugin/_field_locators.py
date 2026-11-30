# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Build physical plugin locators shared by the parser and the binary writer."""

import logging

from transbridge.converter.translation_entry import TranslationEntry

_log = logging.getLogger("PluginParser")


def plugin_field_locators(strings_with_context, *, progress_callback=None):
    """Build one locator per physical field, before conflict resolution and empty-text filtering."""
    total = len(strings_with_context)
    _log.info("Extracted %d strings from plugin", total)
    dial_editors = {
        ps.form_id.partition("|")[0]: ps.editor_id
        for ps in strings_with_context
        if ps.type and ps.type.startswith("DIAL ") and ps.editor_id
    }
    items = []
    filled = 0
    for index, ps in enumerate(strings_with_context):
        if progress_callback:
            progress_callback(index + 1, total, f"{ps.editor_id or '<None>'}_{ps.type}")
        if ps.editor_id is None and ps.type and ps.type.startswith("INFO "):
            topic = getattr(ps.context, "dialogue_topic", None)
            if topic and (editor := dial_editors.get(topic.partition("|")[0])):
                ps.editor_id = editor
                filled += 1
        items.append(TranslationEntry.create_from_plugin_entry(ps, source_order=index))
    if filled:
        _log.debug("Filled INFO editor_id from DIAL for %d entries", filled)
    return items
