# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Per-run evidence from tool observations actually retained in a sent request."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import uuid4

from transbridge.application.io.identity import EntryKey
from transbridge.application.io.mutation import EntrySnapshot

from .scope import AgentScope

_TEXT_FIELDS = ("original", "translation")


@dataclass(frozen=True, slots=True)
class _Candidate:
    row: dict
    snapshot: EntrySnapshot | None


def _complete(intervals: list[tuple[int, int]], length: int) -> bool:
    end = 0
    for start, stop in sorted(intervals):
        if start > end:
            break
        end = max(end, stop)
    return end == length


class ReadEvidence:
    """One ledger per investigation. IDs from other ledgers never resolve here."""

    def __init__(self, scope: AgentScope, *, request_id: str, revision: int, dispatch_id: str, run_id: str):
        if not request_id or not dispatch_id or not run_id or type(revision) is not int or revision < 0:
            raise ValueError("缺少调查运行身份")
        self._scope = scope
        self._owner = dict(request_id=request_id, revision=revision, dispatch_id=dispatch_id, run_id=run_id)
        self._candidates: dict[str, _Candidate] = {}
        self._delivered: dict[str, str] = {}

    def _issue(self, row: dict, snapshot: EntrySnapshot | None = None) -> dict:
        identifier = uuid4().hex
        row = dict(row, evidence_id=identifier)
        self._candidates[identifier] = _Candidate(row, snapshot)
        return row.copy()

    def entries(self, keys: Iterable[EntryKey], *, offset: int, limit: int) -> list[dict]:
        """Offsets are Unicode character indices, independently clamped for each field."""
        if type(offset) is not int or offset < 0 or type(limit) is not int or limit <= 0:
            raise ValueError("无效的词条读取区间")
        snapshots = self._scope.read(keys)
        if any(offset and offset >= max(len(entry.original), len(entry.translation)) for entry in snapshots):
            raise ValueError("读取区间超出词条长度")
        rows = []
        for entry in snapshots:
            row = {
                "entry_key": entry.entry_key.serialize(),
                "entry_revision": entry.revision.value,
                "stage": entry.stage,
                "context": entry.context,
                "offset": offset,
            }
            for field in _TEXT_FIELDS:
                text = getattr(entry, field)
                row[field] = text[offset : offset + limit]
                row[f"{field}_length"] = len(text)
            rows.append(self._issue(row, entry))
        return rows

    def terminology(self, term: str) -> dict:
        resolution = self._scope.resolve(term)
        snapshot = resolution.snapshot
        decision = resolution.decision
        rows = []
        if decision is not None:
            rows.append(
                self._issue({
                    "term_id": decision.term_id,
                    "original": decision.original,
                    "translation": decision.translation,
                    "terminology_version": snapshot.snapshot_identity,
                })
            )
        return {"entries": rows, "status": snapshot.status.value, "blocked": resolution.blocks_legacy_fallback}

    def confirm_delivery(self, attempt_id: str, observations: Iterable[dict]) -> None:
        """A sender calls this only for known delivery, using the final request's retained rows."""
        if not isinstance(attempt_id, str) or not attempt_id.strip():
            raise ValueError("缺少已交付的模型尝试标识")
        for row in observations:
            identifier = row.get("evidence_id")
            if not isinstance(identifier, str) or (candidate := self._candidates.get(identifier)) is None:
                continue
            # A clipped observation may retain complete rows, but a truncated row
            # cannot establish which of its fields survived. Never infer the rest.
            if row == candidate.row and all(type(value) is type(row[key]) for key, value in candidate.row.items()):
                self._delivered.setdefault(identifier, attempt_id)

    def evidence(self, evidence_ids: Iterable[str]) -> list[dict]:
        identifiers = tuple(evidence_ids)
        if not identifiers or any(not isinstance(i, str) or i not in self._delivered for i in identifiers):
            raise ValueError("缺少本次调查中已交付的有效证据")
        candidates = [self._candidates[i] for i in dict.fromkeys(identifiers)]
        expected = {}
        for item in candidates:
            snapshot = item.snapshot
            if snapshot is not None and expected.setdefault(snapshot.entry_key, snapshot) != snapshot:
                raise ValueError("同一词条的调查快照不一致")
        self._scope.require_current()
        if expected and self._scope.read(expected) != tuple(expected.values()):
            raise ValueError("调查时的词条内容已变化")
        return [
            dict(
                item.row,
                **self._owner,
                attempt_id=self._delivered[item.row["evidence_id"]],
                source_id=self._scope.source_id,
                version=self._scope.version,
            )
            for item in candidates
        ]

    def coverage(self) -> dict:
        keys = self._scope.keys
        if not keys:
            return {
                "total": None if keys is None else 0,
                "complete": 0,
                "partial": 0,
                "unread": None if keys is None else 0,
                "reason": "授权选区未知" if keys is None else "授权选区为空",
            }
        self._scope.require_current()
        intervals = defaultdict(lambda: defaultdict(list))
        snapshots = {}
        for identifier in self._delivered:
            candidate = self._candidates[identifier]
            snapshot = candidate.snapshot
            if snapshot is None:
                continue
            key, row = snapshot.entry_key, candidate.row
            if snapshots.setdefault(key, snapshot) != snapshot:
                raise ValueError("同一词条的调查快照不一致")
            for field in _TEXT_FIELDS:
                start = min(row["offset"], row[f"{field}_length"])
                intervals[key][field].append((start, start + len(row[field])))
        complete = sum(
            all(_complete(intervals[key][field], len(getattr(snapshot, field))) for field in _TEXT_FIELDS)
            for key, snapshot in snapshots.items()
        )
        return {
            "total": len(keys),
            "complete": complete,
            "partial": len(snapshots) - complete,
            "unread": len(keys) - len(snapshots),
            "reason": "",
        }
