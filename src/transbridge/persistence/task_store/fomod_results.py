# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable installer results in the owning task's existing SQLite transaction."""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import UTC, datetime
import json
from pathlib import Path
from typing import TYPE_CHECKING

from transbridge.application.contracts import OperationOutcome
from transbridge.application.tasks.history import TASKS_MANAGE_PERMISSION
from transbridge.translation_memory.library_tm_adapter import normalize_library_locale

from .connection import TaskStoreError, encode, transaction
from .identity import claim_run

if TYPE_CHECKING:
    from transbridge.application.fomod.history import FomodHistory, FomodSummary
    from transbridge.application.fomod.models import PipelineResult
    from transbridge.application.tasks import OwnerRef

_SUMMARY = "fomod.summary.v1"
_REPORT = "fomod.review.v1"


def _scope(actor: OwnerRef):
    if TASKS_MANAGE_PERMISSION in actor.permissions:
        return "", ()
    return (
        " AND owner_id = ? AND session_id IS ? AND entrypoint = ? AND project_id IS ? AND variant_id IS ?",
        (actor.owner_id, actor.session_id, actor.entrypoint, actor.project_id, actor.variant_id),
    )


def _target_locale(value: str) -> str:
    return value.strip().casefold().replace("-", "_")


class FomodResults:
    """Keep summary reads cheap, and exclude images, input paths and execution credentials."""

    def __init__(self, path: Path):
        self._path = path

    def save(
        self,
        owner: OwnerRef,
        report: PipelineResult,
        *,
        new_archive: str,
        game: str = "skyrimse",
        source_locale: str = "en_US",
    ) -> None:
        from transbridge.application.fomod.history import FomodSummary

        review = report.review
        if review is None or report.outcome not in {OperationOutcome.COMPLETED, OperationOutcome.PARTIAL}:
            return
        archive = next((a.location for a in report.artifacts if a.kind == "published-archive" and a.verified), "")
        summary = FomodSummary(
            report.run_id,
            Path(new_archive).name,
            datetime.now(UTC).isoformat(),
            game,
            normalize_library_locale(source_locale),
            report.target_locale,
            review.status,
            sum(row.reusable and bool(row.identity) for row in review.rows),
        )
        # Never persist resumable arguments or staging paths. History is evidence, not a replay token.
        payload = encode({
            "rows": [asdict(row) for row in review.rows],
            "scope": review.scope,
            "diff": review.diff,
            "diagnostics": [d.code for d in report.diagnostics],
            "output_archive": archive,
        })
        with transaction(self._path, write=True) as db:
            existing = db.execute("SELECT * FROM run WHERE run_id = ?", (report.run_id,)).fetchone()
            if existing is not None:
                # claim_run allows missing values for recovery imports. A FOMOD result requires the exact owner.
                fields = ("owner_id", "session_id", "entrypoint", "project_id", "variant_id")
                if any(existing[key] != getattr(owner, key) for key in fields):
                    raise TaskStoreError("FOMOD result owner mismatch")
                if existing["terminal"] and json.loads(existing["terminal"])["job_type"] != "operation.fomod":
                    raise TaskStoreError("FOMOD result cannot be attached to a different task type")
                summary = replace(summary, created_at=existing["created_at"])
            claim_run(
                db,
                report.run_id,
                owner_id=owner.owner_id,
                session_id=owner.session_id,
                entrypoint=owner.entrypoint,
                project_id=owner.project_id,
                variant_id=owner.variant_id,
                created_at=summary.created_at,
            )
            for name, value in ((_SUMMARY, encode(asdict(summary))), (_REPORT, payload)):
                prior = db.execute(
                    "SELECT value FROM run_field WHERE run_id = ? AND name = ?", (report.run_id, name)
                ).fetchone()
                if prior is None:
                    db.execute("INSERT INTO run_field VALUES (?, ?, ?)", (report.run_id, name, value))
                elif prior["value"] != value:
                    raise TaskStoreError("A different FOMOD result already exists for this task")

    def list(
        self, actor: OwnerRef, *, game=None, source_locale=None, target_locale=None, limit=100
    ) -> tuple[FomodSummary, ...]:
        if type(limit) is not int or limit < 0:
            raise ValueError("Invalid FOMOD history limit")
        clause, values = _scope(actor)
        source = normalize_library_locale(source_locale) if source_locale else None
        target = _target_locale(target_locale) if target_locale else None
        with transaction(self._path) as db:
            if db is None or not limit:
                return ()
            rows = db.execute(
                "SELECT run_id, value FROM run JOIN run_field USING (run_id) WHERE deleted = 0 AND name = ?"
                + clause
                + " ORDER BY created_at DESC, run_id DESC",
                (_SUMMARY, *values),
            )
            matches = []
            for row in rows:
                summary = _summary(row["run_id"], row["value"])
                if game and game != summary.game or source and source != summary.source_locale:
                    continue
                if target and target != _target_locale(summary.target_locale):
                    continue
                matches.append(summary)
                if len(matches) == limit:
                    break
            return tuple(matches)

    def contains(self, actor: OwnerRef, run_id: str) -> bool:
        clause, values = _scope(actor)
        with transaction(self._path) as db:
            return (
                db is not None
                and db.execute(
                    "SELECT 1 FROM run JOIN run_field USING (run_id) WHERE deleted = 0 AND run_id = ? AND name = ?"
                    + clause,
                    (run_id, _REPORT, *values),
                ).fetchone()
                is not None
            )

    def load(self, actor: OwnerRef, run_id: str) -> FomodHistory:
        from transbridge.application.fomod.history import FomodHistory
        from transbridge.application.fomod.review import ReviewReport, ReviewRow

        clause, values = _scope(actor)
        with transaction(self._path) as db:
            fields = (
                {}
                if db is None
                else dict(
                    db.execute(
                        "SELECT name, value FROM run JOIN run_field USING (run_id) WHERE deleted = 0 AND run_id = ?"
                        " AND name IN (?, ?)" + clause,
                        (run_id, _SUMMARY, _REPORT, *values),
                    )
                )
            )
        if len(fields) != 2:
            raise TaskStoreError("FOMOD result is unavailable or outside this task owner")
        summary = _summary(run_id, fields[_SUMMARY])
        try:
            data = json.loads(fields[_REPORT])
            rows = tuple(ReviewRow(**{**row, "candidates": tuple(row["candidates"])}) for row in data["rows"])
            if any(type(row.trusted) is not bool or type(row.stage) is not int for row in rows):
                raise ValueError("Invalid FOMOD translation status")
            if not isinstance(data["output_archive"], str):
                raise ValueError("Invalid FOMOD output reference")
            if sum(row.reusable and bool(row.identity) for row in rows) != summary.reusable_count:
                raise ValueError("FOMOD translation count mismatch")
            review = ReviewReport(
                rows=rows,
                scope=data["scope"],
                status=summary.status,
                diff=tuple((key, count) for key, count in data["diff"]),
            )
            return FomodHistory(summary, review, data["output_archive"], tuple(data["diagnostics"]))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise TaskStoreError("Invalid FOMOD review data") from exc


def _summary(run_id: str, raw: str) -> FomodSummary:
    from transbridge.application.fomod.history import FomodSummary

    try:
        result = FomodSummary(**json.loads(raw))
        datetime.fromisoformat(result.created_at)
        if result.status not in {"analysis", "review", "published"}:
            raise ValueError("Unknown FOMOD result status")
    except (TypeError, ValueError) as exc:
        raise TaskStoreError("Invalid FOMOD summary") from exc
    if result.run_id != run_id:
        raise TaskStoreError("FOMOD summary does not match the requested task")
    return result
