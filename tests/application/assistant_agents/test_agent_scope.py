from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.conftest import make_entry, make_test_collection
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.io.identity import EntryKey


def test_scope_only_reads_authorized_batches_and_preserves_selection_order():
    collection = make_test_collection(201)
    keys = tuple(row.identity for row in collection)
    batches = []

    def read(requested):
        batches.append(requested)
        return tuple(collection.get(key) for key in reversed(requested))

    scope = AgentScope(source_id="source", version="v1", keys=keys, read_batch=read, current=lambda: True)
    assert [entry.entry_key for entry in scope.matching()] == list(keys)
    assert [len(batch) for batch in batches] == [200, 1]
    with pytest.raises(ValueError, match="授权"):
        scope.read((EntryKey(keys[0].namespace, keys[0].local_key, ""),))
    assert len(batches) == 2


def test_same_local_key_cannot_substitute_another_original_or_a_missing_row():
    row = make_entry(original="A")
    wrong = replace(row, requires_original_match=True)
    key = replace(row.identity, original="")
    for returned in [(), (wrong,), (row,)]:
        scope = AgentScope(
            source_id="source", version="v1", keys=(key,), read_batch=lambda _: returned, current=lambda: True
        )
        with pytest.raises(ValueError, match="缺失"):
            scope.read((key,))


def test_version_is_rechecked_after_storage_read():
    row = make_entry()
    state = SimpleNamespace(valid=True)

    def read(_):
        state.valid = False
        return (row,)

    scope = AgentScope(
        source_id="source", version="v1", keys=(row.identity,), read_batch=read, current=lambda: state.valid
    )
    with pytest.raises(ValueError, match="失效"):
        scope.read((row.identity,))
