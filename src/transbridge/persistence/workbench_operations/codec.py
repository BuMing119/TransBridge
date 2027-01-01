# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Encode edit values once. Commit evidence references immutable edits."""

import json
import sqlite3

from transbridge.application.io.identity import EntryKey, EntryRevision, ExternalEntryRef, Provenance
from transbridge.application.io.mutation import EntrySnapshot
from transbridge.application.workbench_api.operations import OperationRecord
from transbridge.application.workbench_api.proposals import Proposal
from transbridge.application.workbench_edits import EntryEdit
from transbridge.persistence.project_store.entry_codec import encode_json, immutable_json


def encode_proposals(proposals: tuple[Proposal, ...]) -> str:
    return encode_json([_proposal_values(item) for item in proposals])


def _proposal_values(proposal: Proposal) -> dict:
    row = proposal.before
    return {
        "ref": proposal.ref,
        "reason": proposal.reason,
        "translation": proposal.edit.translation,
        "stage": proposal.edit.stage,
        "key": row.entry_key.to_dict(),
        "legacy_id": row.legacy_id,
        "original": row.original,
        "before_translation": row.translation,
        "before_stage": row.stage,
        "context": row.context,
        "external_refs": [item.to_dict() for item in row.external_refs],
        "revision": row.revision.value,
        "provenance": [item.to_dict() for item in row.provenance],
        "metadata": row.metadata,
        "string_id": row.string_id,
    }


def _proposal(value: dict) -> Proposal:
    before = EntrySnapshot(
        entry_key=EntryKey.from_dict(value["key"]),
        legacy_id=value["legacy_id"],
        original=value["original"],
        translation=value["before_translation"],
        stage=value["before_stage"],
        context=value["context"],
        external_refs=tuple(ExternalEntryRef.from_dict(item) for item in value["external_refs"]),
        revision=EntryRevision(value["revision"]),
        provenance=tuple(Provenance.from_dict(item) for item in value["provenance"]),
        metadata=immutable_json(value["metadata"]),
        string_id=value["string_id"],
    )
    return Proposal(value["ref"], EntryEdit(before, value["translation"], value["stage"]), value["reason"])


def decision_values(record: OperationRecord) -> tuple:
    by_key = {item.key: item.ref for item in record.approved}
    return (
        record.revision,
        record.status,
        encode_json([item.ref for item in record.approved]),
        encode_json([by_key[row.entry_key] for row in record.after]),
        encode_json(record.conflicts),
    )


def decode_record(row: sqlite3.Row) -> OperationRecord:
    proposals = tuple(_proposal(value) for value in json.loads(row["proposals"]))
    by_ref = {item.ref: item for item in proposals}
    approved = tuple(by_ref[ref] for ref in json.loads(row["approved"]))
    evidence = {item.ref: item.after for item in approved}
    return OperationRecord(
        grant_id=row["grant_id"],
        operation_id=row["operation_id"],
        project_id=row["project_id"],
        variant_id=row["variant_id"],
        source=row["source"],
        project_operation_id=row["project_operation_id"],
        # Unsubmitted requests in legacy journals can never be executed.
        status="cancelled" if row["status"] == "awaiting_review" else row["status"],
        proposals=proposals,
        created_at=row["created_at"],
        undo_of=row["undo_of"],
        approved=approved,
        after=tuple(evidence[ref] for ref in json.loads(row["confirmed"])),
        conflicts=tuple(json.loads(row["conflicts"])),
        revision=row["revision"],
    )
