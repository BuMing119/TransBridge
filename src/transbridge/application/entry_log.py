# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Whitelist entry evidence shared by project and file operations."""

from itertools import batched


def record_entries(group, entries, *, kind="entries", **scope):
    if not group.enabled:
        return
    try:
        for batch in batched(entries, 256):
            if not group.enabled:
                break
            rows = []
            for item in batch:
                # The project store separates the immutable original from its Variant state.
                entry = getattr(item, "state", item)
                source = getattr(item, "snapshot", item) if entry is not item else item
                identity = getattr(entry, "identity", None) or entry.entry_key
                row = {
                    "key": identity.to_dict(),
                    "translation": entry.translation,
                    "stage": getattr(entry.stage, "value", entry.stage),
                    "revision": entry.revision.value,
                }
                if hasattr(source, "original"):
                    row.update(original=source.original, string_id=source.string_id)
                if hasattr(entry, "tombstone"):
                    row["tombstone"] = entry.tombstone
                rows.append(row)
            group.event(kind, rows=rows, **scope)
    except Exception as exc:
        group.mark_incomplete()
        group.event("incomplete", section=kind, error=type(exc).__name__, **scope)
