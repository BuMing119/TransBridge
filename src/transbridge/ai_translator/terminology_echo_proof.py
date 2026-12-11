# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Prove which synchronized remote terms belong to one frozen AI run."""

from collections.abc import Callable, Iterable

from transbridge.application.terminology.models import TermDecision
from transbridge.application.terminology_sync.mapping import local_content
from transbridge.application.terminology_sync.models import (
    TerminologySyncBaseline,
    TerminologySyncItemLink,
    TerminologySyncOutcome,
    TerminologySyncTombstone,
)
from transbridge.application.translation.terminology_run_snapshot import TerminologyRunSnapshotRef

from .legacy_term_policy import ConfirmedTerminologyEchoLink, FrozenTerminologyEchoLinks


def unmapped_profile_echo_links(ref: TerminologyRunSnapshotRef) -> FrozenTerminologyEchoLinks:
    return FrozenTerminologyEchoLinks(
        ref.local_project_id,
        ref.local_variant_id,
        "profiled-effective:no-remote-target",
        "unavailable",
        available=False,
        diagnostic=(
            "ParaTranz legacy terminology is disabled for a profiled AI run until an explicit "
            "profile-to-remote mapping is available"
        ),
    )


def freeze_sync_echo_links(
    ref: TerminologyRunSnapshotRef,
    remote_target_id: str,
    baseline: TerminologySyncBaseline | None,
    load_decisions: Callable[[], Iterable[TermDecision]],
    item_links: Iterable[TerminologySyncItemLink],
) -> FrozenTerminologyEchoLinks:
    """Read decisions and consume links only after the baseline identifies this exact version."""
    if (
        baseline is None
        or ref.version_id is None
        or ref.content_digest is None
        or baseline.local_version_id != ref.version_id
        or baseline.local_content_digest != ref.content_digest
    ):
        return FrozenTerminologyEchoLinks(
            ref.local_project_id,
            ref.local_variant_id,
            remote_target_id,
            "unavailable" if baseline is None else str(baseline.revision),
            available=False,
            diagnostic="the exact terminology sync baseline is unavailable for this AI run",
        )

    decisions = {decision.term_id: decision for decision in load_decisions()}
    confirmed = []
    for link in item_links:
        decision = decisions.get(link.local_term_id or "")
        if (
            decision is None
            or link.remote_id is None
            or link.local_version_id != ref.version_id
            or link.tombstone is not TerminologySyncTombstone.LIVE
            or link.last_outcome not in {TerminologySyncOutcome.CONFIRMED, TerminologySyncOutcome.RECONCILED}
            or link.common_content_digest != local_content(decision).digest
        ):
            continue
        confirmed.append(
            ConfirmedTerminologyEchoLink(
                local_project_id=ref.local_project_id,
                local_variant_id=ref.local_variant_id,
                remote_target_id=remote_target_id,
                remote_term_id=str(link.remote_id),
                local_term_id=decision.term_id,
                local_version_id=ref.version_id,
                # The filter checks the whole-version digest; item equality was proven above.
                local_content_digest=baseline.local_content_digest,
                original=decision.original,
                translation=decision.translation,
            )
        )
    return FrozenTerminologyEchoLinks(
        ref.local_project_id, ref.local_variant_id, remote_target_id, str(baseline.revision), tuple(confirmed)
    )
