from dataclasses import replace
from datetime import UTC, datetime

from transbridge.ai_translator.term_formats import TermEntry
from transbridge.application.ports.paratranz_terms import ParaTranzTerm, ParaTranzTermSnapshot
from transbridge.application.terminology_sync.execution_models import TerminologySyncItemStatus
from transbridge.application.terminology_sync.mapping import remote_content
from transbridge.application.terminology_sync.plan_models import (
    TerminologySyncAction,
    TerminologySyncPlanItem,
    TerminologySyncReason,
)
from transbridge.application.terminology_sync.reconciliation import reconcile_remote_writes


def test_unknown_writes_require_evidence_for_the_intended_action_and_identity():
    sword = ParaTranzTerm(1, TermEntry("Sword", "剑", "paratranz"), "r1", "1" * 64)
    duplicate = replace(sword, remote_id=2, server_revision="r2")
    bow = ParaTranzTerm(3, TermEntry("Bow", "弓", "paratranz"), "r3", "3" * 64)
    snapshot = ParaTranzTermSnapshot(123, (sword, duplicate, bow), "a" * 64, datetime(2026, 8, 30, tzinfo=UTC), True)
    create = TerminologySyncPlanItem(
        "create",
        TerminologySyncAction.CREATE_REMOTE,
        TerminologySyncReason.UNKNOWN_OUTCOME,
        local=remote_content(sword.entry),
    )
    update = replace(create, item_id="update", action=TerminologySyncAction.UPDATE_REMOTE, remote_id=2)
    delete = replace(create, item_id="delete", action=TerminologySyncAction.DELETE_REMOTE, local=None, remote_id=4)
    items = (
        create,
        update,
        replace(update, item_id="wrong-id", remote_id=3),
        delete,
        replace(delete, item_id="live", remote_id=1),
    )

    outcomes = reconcile_remote_writes(items, snapshot)

    assert tuple(outcome.item_id for outcome in outcomes) == tuple(item.item_id for item in items)
    assert [(outcome.status, outcome.remote_id) for outcome in outcomes] == [
        (TerminologySyncItemStatus.UNKNOWN, None),
        (TerminologySyncItemStatus.RECONCILED, 2),
        (TerminologySyncItemStatus.UNKNOWN, 3),
        (TerminologySyncItemStatus.RECONCILED, 4),
        (TerminologySyncItemStatus.UNKNOWN, 1),
    ]
    assert outcomes[1].remote_revision == "r2"
    assert outcomes[1].remote_observed_digest == duplicate.observed_digest
