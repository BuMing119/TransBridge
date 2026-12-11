# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prepare the desktop projection of an admitted source without installing it."""


def opened_source(hydration, *, strings_lookup, note):
    from .coordinators.open_file_coordinator import OpenedSourceView
    from .source_hydration import source_slot_key

    return OpenedSourceView(source_slot_key(hydration), hydration, strings_lookup, "chinese", note)
