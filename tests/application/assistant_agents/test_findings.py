# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Check aggregation with genuinely delivered entry fragments."""

from copy import deepcopy
from dataclasses import replace

import pytest

from tests.conftest import make_entry
from transbridge.application.assistant_agents.findings import aggregate_suggestions, extract_suggestion
from transbridge.application.assistant_agents.read_evidence import ReadEvidence
from transbridge.application.assistant_agents.scope import AgentScope
from transbridge.application.io.identity import EntryRevision


def material_for(rows, *, run="run", proposal="建议", pieces=((0, 100),), source="source", version="v1"):
    entries = {row.identity: row for row in rows}
    scope = AgentScope(
        source_id=source,
        version=version,
        keys=tuple(entries),
        read_batch=lambda keys: (entries[k] for k in keys),
        current=lambda: True,
    )
    owner = {"request_id": "r", "revision": 1, "dispatch_id": "dispatch-" + run, "run_id": run}
    ledger = ReadEvidence(scope, **owner)
    ids = []
    for i, (start, length) in enumerate(pieces):
        observations = ledger.entries(scope.keys, offset=start, limit=length)
        ledger.confirm_delivery(f"{run}-attempt-{i}", observations)
        ids.extend(row["evidence_id"] for row in observations)
    proofs = ledger.evidence(ids)
    return {
        "kind": "assistant_agent_result",
        "version": 1,
        **owner,
        "coverage": ledger.coverage(),
        "gaps": [],
        "findings": [{"reason": "依据" + run, "suggestion": proposal, "evidence_ids": ids, "evidence": proofs}],
    }


def _candidate(material):
    return extract_suggestion(material, index=0, version=4, item_ids=("edit",))


def test_merging_preserves_each_reference_and_does_not_prefer_one_conflict():
    rows = [make_entry(original="Sword", translation="甲")]
    samples = [
        _candidate(material_for(rows, run=run, proposal=proposal))
        for run, proposal in [("terms", "剑"), ("voice", "剑"), ("alternate", "刀")]
    ]
    sword, knife = aggregate_suggestions([*samples, samples[0]])
    assert sword.conflict and knife.conflict
    assert sword.reasons == ("依据terms", "依据voice")
    assert [ref["run_id"] for ref in sword.refs] == ["terms", "voice"]
    assert knife.suggestion == "刀"
    assert sword.matches(rows[0].snapshot())
    assert not sword.matches(replace(rows[0].snapshot(), revision=EntryRevision(1)))


def test_group_identity_preserves_missing_and_empty_original_source_version_and_baseline():
    row = make_entry("shared")
    targets = [
        row,
        replace(row, requires_original_match=True),
        replace(row, original="另一条", requires_original_match=True),
        replace(row, stage=3),
        replace(row, translation="新译文"),
        replace(row, revision=EntryRevision(1)),
    ]
    candidates = [_candidate(material_for([entry])) for entry in targets]
    candidates.extend([_candidate(material_for([row], source="other")), _candidate(material_for([row], version="v2"))])
    grouped = aggregate_suggestions(candidates)
    assert len(grouped) == 8 and not any(s.conflict for s in grouped)
    assert [s.entry_key.original for s in grouped[:3]] == [None, "", "另一条"]


def test_reassemble_only_cited_ranges_without_gaps_or_inconsistent_overlap():
    row = make_entry(original="abc🙂123456", translation="甲\r\n")
    whole = material_for([row], pieces=((5, 8), (2, 4), (0, 4)))
    candidate = _candidate(whole)
    assert candidate.original == row.original and candidate.translation == row.translation
    assert candidate.matches(row.snapshot())
    gap = material_for([row], pieces=((0, 4), (5, 8)))
    with pytest.raises(ValueError, match="连续"):
        _candidate(gap)
    whole["findings"][0]["evidence"][1]["original"] = "yyyy"
    with pytest.raises(ValueError, match="不一致"):
        _candidate(whole)


def test_target_must_be_unique_or_explicit_and_from_this_observation():
    rows = [make_entry("a", "A"), make_entry("b", "B")]
    material = material_for(rows)
    finding = material["findings"][0]
    with pytest.raises(ValueError, match="唯一"):
        _candidate(material)
    finding["target_evidence_id"] = finding["evidence_ids"][1]
    assert _candidate(material).entry_key == rows[1].identity
    finding["target_evidence_id"] = "missing"
    with pytest.raises(ValueError, match="唯一"):
        _candidate(material)


@pytest.mark.parametrize("damage", ["foreign", "empty", "no_attempt", "question", "same", "partial"])
def test_missing_or_unproven_evidence_cannot_be_applied(damage):
    material = material_for([make_entry(original="A", translation="甲")])
    finding = material["findings"][0]
    if damage == "question":
        del finding["suggestion"]
        assert _candidate(material) is None
        return
    if damage == "same":
        finding["suggestion"] = "甲"
        assert _candidate(material) is None
        return
    row = finding["evidence"][0]
    if damage == "foreign":
        row["run_id"] = "foreign"
    elif damage == "empty":
        finding["evidence"] = []
    elif damage == "no_attempt":
        row["attempt_id"] = ""
    elif damage == "partial":
        row["translation_length"] = 2
    before = deepcopy(material)
    with pytest.raises(ValueError):
        _candidate(material)
    assert material == before
