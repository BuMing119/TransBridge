# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Look up exact Variant identities for result merges and inverse commands."""

from bisect import bisect_left
from operator import attrgetter

from transbridge.persistence.v2.deferred_variant_rows import DeferredVariantRows


def target_records(entries, keys):
    """Use the Snapshot's sorted-key invariant without rebuilding a full index.

    Sparse batches use indexed lookup. A dense batch walks the tuple once so a
    complete-source application does not regress to one binary search per row.
    """
    if isinstance(entries, DeferredVariantRows):
        return {entry.entry_key: entry for entry in entries.get_many(keys)}
    if len(keys) * max(1, len(entries).bit_length()) > len(entries):
        return {entry.entry_key: entry for entry in entries if entry.entry_key in keys}
    records = {}
    entry_key = attrgetter("entry_key")
    for key in keys:
        index = bisect_left(entries, key, key=entry_key)
        if index < len(entries) and (entry := entries[index]).entry_key == key:
            records[key] = entry
    return records
