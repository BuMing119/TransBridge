"""Label projections preserve exact identities and the scope of each write."""

from unittest.mock import Mock

from transbridge.application.projections import ProjectionSnapshot
from transbridge.converter.translation_entry import TranslationEntry
from transbridge.ui.project_labels import prepare_label_replacement, project_entry_labels
from transbridge.ui.project_rows import ProjectRowsCollection


def states(*items):
    return ProjectionSnapshot(
        "test",
        1,
        0,
        {
            "entries": [
                {"entry_key": {"namespace": source, "local_key": key}, "labels": labels}
                for source, key, labels in items
            ]
        },
    ).values["entries"]


def test_unchanged_memberships_reused_with_source_isolation():
    raw = states(("a", "same", ["one"]), ("b", "same", ["two"]))
    labels, exact = project_entry_labels(raw, {})
    assert labels == {"same": {"two"}}
    assert exact == {("a", "same"): {"one"}, ("b", "same"): {"two"}}
    _, again = project_entry_labels(raw, exact)
    assert again is exact
    changed = states(("a", "same", ["one"]), ("b", "new", []))
    labels, updated = project_entry_labels(changed, exact)
    assert updated[("a", "same")] is exact[("a", "same")]
    assert ("b", "same") not in updated
    assert labels == {"same": {"one"}, "new": set()}


def test_duplicate_labels_cannot_preserve_removed_membership():
    _, previous = project_entry_labels(states(("a", "key", ["one", "two"])), {})
    _, updated = project_entry_labels(states(("a", "key", ["one", "one"])), previous)
    assert updated[("a", "key")] == {"one"}


def test_full_replacement_resolves_legacy_priority_and_separates_original_matched_entries():
    ordinary = TranslationEntry("display", "local", "one", "", 0, None)
    first, second = (
        TranslationEntry("shared", "shared", original, "", 0, None, requires_original_match=True)
        for original in ("first", "second")
    )
    provided = {
        ordinary.id: set(),
        ordinary.identity.serialize(): {"serialized"},
        ordinary.key: {"local"},
        first.id: {"ambiguous"},
        first.identity.serialize(): {"exact"},
    }

    labels, only_listed = prepare_label_replacement((ordinary, first, second), provided, {}, {})

    assert not only_listed
    assert labels == {ordinary.identity: set(), first.identity: {"exact"}, second.identity: set()}
    assert labels[first.identity] is not provided[first.identity.serialize()]
    del provided[ordinary.id]
    assert prepare_label_replacement((ordinary,), provided, {}, {})[0][ordinary.identity] == {"serialized"}
    del provided[ordinary.identity.serialize()]
    assert prepare_label_replacement((ordinary,), provided, {}, {})[0][ordinary.identity] == {"local"}


def test_paged_replacement_requests_only_changes_and_empty_exact_edits_skip_page_reads():
    rows = Mock(spec=ProjectRowsCollection)
    provided, library = {"display": {"keep"}}, {"keep": {}}
    assert prepare_label_replacement(rows, provided, library, library, exact_changes={}) == ({}, True)
    rows.label_changes.assert_not_called()
    assert prepare_label_replacement(rows, provided, library, library) == (rows.label_changes.return_value, True)
    rows.label_changes.assert_called_once_with(provided, library, removing_library_labels=False)
    prepare_label_replacement(rows, provided, library, {"keep": {}, "removed": {}})
    rows.label_changes.assert_called_with(provided, library, removing_library_labels=True)
    assert prepare_label_replacement(None, provided, library, {}) == (provided, False)
