# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Project label membership between display keys and exact entry identities."""

from transbridge.application.io.identity import EntryKey
from transbridge.application.workbench_filters import entry_label_key as entry_label_key


def exact_label_key(identity: EntryKey) -> tuple[str, ...]:
    base = (identity.namespace.value, identity.local_key)
    return base if identity.original is None else (*base, identity.original)


def prepare_label_replacement(collection, provided, library, previous_library, *, exact_changes=None):
    """Return command membership and whether unlisted entries must retain their labels."""
    if exact_changes is not None:
        return exact_changes, True
    if collection is None:
        return provided, False

    from transbridge.ui.project_rows import ProjectRowsCollection

    if isinstance(collection, ProjectRowsCollection):
        changes = collection.label_changes(
            provided, library, removing_library_labels=bool(previous_library.keys() - library)
        )
        return changes, True

    membership = {}
    for entry in collection:
        identity = entry.identity
        keys = (identity.serialize(),) if entry.requires_original_match else (entry.id, identity.serialize(), entry.key)
        labels = next((provided[key] for key in keys if key in provided), ())
        membership[identity] = set(labels)
    return membership, False


def project_entry_labels(states, previous):
    labels = {}
    exact = {}
    for entry in states:
        key = entry.get("entry_key") or {}
        local = key.get("local_key")
        if local is None:
            continue
        local = str(local)
        namespace = key.get("namespace")
        entry_key = None if namespace is None else EntryKey.from_dict(dict(key))
        identity = None if entry_key is None else exact_label_key(entry_key)
        raw_labels = entry.get("labels", ())
        existing = previous.get(identity)
        if (
            existing is not None
            and len(raw_labels) == len(existing)
            and all(any(str(v) == label for v in raw_labels) for label in existing)
        ):
            membership = existing
        else:
            membership = {str(v) for v in raw_labels}
        label_key = entry_key.serialize() if entry_key is not None and entry_key.original is not None else local
        labels[label_key] = membership
        if identity is not None:
            exact[identity] = membership
    return labels, previous if exact == previous else exact
