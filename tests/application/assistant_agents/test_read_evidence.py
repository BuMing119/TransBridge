from dataclasses import replace

import pytest

from tests.conftest import make_entry, make_test_collection
from transbridge.application.assistant_agents.read_evidence import ReadEvidence
from transbridge.application.assistant_agents.scope import AgentScope


def _ledger(scope, run="run"):
    return ReadEvidence(scope, request_id="request", revision=2, dispatch_id="dispatch", run_id=run)


def _scope(rows):
    by_key = {row.identity: row for row in rows}
    return AgentScope(
        source_id="source",
        version="v1",
        keys=tuple(by_key),
        read_batch=lambda keys: (by_key[key] for key in keys),
        current=lambda: True,
    )


def test_1000_matches_only_20_delivered_and_repeated_reads_do_not_inflate_coverage():
    scope = _scope(make_test_collection(1000))
    ledger = _ledger(scope)
    hits = tuple(entry.entry_key for entry in scope.matching())
    assert len(hits) == 1000
    observations = ledger.entries(hits[:21], offset=0, limit=500)
    assert ledger.coverage()["unread"] == 1000
    ledger.confirm_delivery("a1", observations[:20])
    ledger.confirm_delivery("a2", ledger.entries(hits[5:20], offset=0, limit=500))
    assert ledger.coverage() == {"total": 1000, "complete": 20, "partial": 0, "unread": 980, "reason": ""}
    with pytest.raises(ValueError, match="证据"):
        ledger.evidence([observations[20]["evidence_id"]])


def test_overlapping_intervals_do_not_cover_holes_and_clipped_or_changed_rows_are_not_proof():
    entry = make_entry(original="a\r\nb😀12345", translation="字")
    ledger = _ledger(_scope([entry]))

    def read(start, length):
        return ledger.entries([entry.identity], offset=start, limit=length)[0]

    rows = [read(0, 3), read(2, 3), read(6, 9)]
    missing = read(5, 2)
    ledger.confirm_delivery("a1", [*rows, dict(missing, original="1")])
    assert ledger.coverage()["partial"] == 1
    assert ledger.coverage()["complete"] == 0
    ledger.confirm_delivery("a2", [missing])
    assert ledger.coverage()["complete"] == 1
    assert ledger.coverage()["partial"] == 0
    (proof,) = ledger.evidence([missing["evidence_id"]])
    assert proof["attempt_id"] == "a2"
    assert proof["offset"] == 5 and proof["original"] == "12" and proof["translation"] == ""
    assert proof["source_id"] == "source" and proof["entry_key"] == entry.identity.serialize()
    assert proof["dispatch_id"] == "dispatch" and proof["revision"] == 2 and proof["run_id"] == "run"


def test_rejects_foreign_or_invented_evidence_and_checks_original_values():
    entry = make_entry(original="v1")
    rows = [entry]
    scope = AgentScope(
        source_id="source", version="v1", keys=(entry.identity,), read_batch=lambda _: rows, current=lambda: True
    )
    first, second = _ledger(scope), _ledger(scope, "other")
    observation = first.entries([entry.identity], offset=0, limit=10)
    ref = observation[0]["evidence_id"]
    second.confirm_delivery("foreign", observation)
    first.confirm_delivery("sent", observation)
    with pytest.raises(ValueError):
        second.evidence([ref])
    with pytest.raises(ValueError):
        first.evidence([ref, "invented"])
    rows[:] = [replace(entry, original="v2")]
    with pytest.raises(ValueError, match="已变化"):
        first.evidence([ref])


@pytest.mark.parametrize("keys, total", [(None, None), ((), 0)])
def test_empty_or_unknown_denominator_is_explicit(keys, total):
    scope = AgentScope(source_id="source", version="v1", keys=keys, read_batch=lambda _: (), current=lambda: True)
    coverage = _ledger(scope).coverage()
    assert coverage["total"] == total and coverage["reason"] and coverage["complete"] == 0
