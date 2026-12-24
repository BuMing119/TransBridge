# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Derive exact edit candidates from cited, delivered observations without reading live values."""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from transbridge.application.io.identity import EntryKey
from transbridge.application.io.mutation import VALID_STAGES, EntrySnapshot


@dataclass(frozen=True, slots=True)
class Suggestion:
    source_id: str
    version: str
    entry_key: EntryKey
    original: str
    translation: str
    stage: int
    context: str | None
    entry_revision: int
    suggestion: str
    reasons: tuple[str, ...]
    refs: tuple[dict, ...]
    item_ids: tuple[str, ...]
    conflict: bool = False
    stale: bool = False
    execution_eligible: bool = False

    @property
    def baseline(self):
        return (
            self.source_id,
            self.version,
            self.entry_key,
            self.entry_revision,
            self.original,
            self.translation,
            self.stage,
            self.context,
        )

    def matches(self, snapshot: EntrySnapshot) -> bool:
        return (
            snapshot.entry_key == self.entry_key
            and snapshot.original == self.original
            and snapshot.translation == self.translation
            and snapshot.stage == self.stage
            and snapshot.context == self.context
            and snapshot.revision.value == self.entry_revision
        )


def _field(rows, name):
    """Reconstruct only from cited ranges. A hole cannot be filled from today's row."""
    length = rows[0][name + "_length"]
    if type(length) is not int or length < 0:
        raise ValueError("证据字段长度无效")
    text = ""
    for row in rows:
        part, start = row[name], min(row["offset"], length)
        if not isinstance(part, str) or row[name + "_length"] != length or start + len(part) > length:
            raise ValueError("证据字段区间无效")
        if start > len(text):
            raise ValueError("缺少连续的原文或译文依据")
        shared = min(len(part), len(text) - start)
        if text[start : start + shared] != part[:shared]:
            raise ValueError("同一词条的重叠片段不一致")
        text += part[shared:]
    if len(text) != length:
        raise ValueError("未完整读取建议目标的原文或译文")
    return text


def _target(finding, material):
    rows = finding["evidence"]
    ids = finding["evidence_ids"]
    owner = ("request_id", "revision", "dispatch_id", "run_id")
    if (
        not isinstance(rows, list)
        or not rows
        or not all(isinstance(row, dict) for row in rows)
        or [row["evidence_id"] for row in rows] != ids
        or len(ids) != len(set(ids))
        or not all(isinstance(i, str) and i for i in ids)
        or any(
            not row["attempt_id"]
            or any(row[k] != material[k] for k in owner)
            or row["source_id"] != rows[0]["source_id"]
            or row["version"] != rows[0]["version"]
            for row in rows
        )
    ):
        raise ValueError("建议缺少本次运行中已交付的有效依据")
    entries = [row for row in rows if "entry_key" in row]
    if "target_evidence_id" in finding:
        targets = {row["entry_key"] for row in entries if row["evidence_id"] == finding["target_evidence_id"]}
    else:
        targets = {row["entry_key"] for row in entries}
    if len(targets) != 1:
        raise ValueError("建议没有唯一的目标词条")
    key = targets.pop()
    parts = [row for row in entries if row["entry_key"] == key]
    if any(type(row["offset"]) is not int or row["offset"] < 0 for row in parts):
        raise ValueError("证据偏移无效")
    return sorted(parts, key=lambda row: row["offset"])


def _verified_parts(finding, material):
    try:
        if not isinstance(finding, dict):
            raise ValueError("调查发现格式无效")
        if "suggestion" not in finding:
            if "target_evidence_id" in finding:
                raise ValueError("指定目标词条时必须提供建议译文")
            return None
        rows = _target(finding, material)
        first = rows[0]
        if any(
            not isinstance(s, str) or not s.strip()
            for s in (
                finding["suggestion"],
                finding["reason"],
                first["source_id"],
                first["version"],
            )
        ):
            raise ValueError("缺少建议、理由或来源版本")
        if (
            type(first["entry_revision"]) is not int
            or first["entry_revision"] < 0
            or type(first["stage"]) is not int
            or first["stage"] not in VALID_STAGES
            or (first["context"] is not None and not isinstance(first["context"], str))
            or any(row[k] != first[k] for row in rows for k in ("entry_revision", "stage", "context"))
        ):
            raise ValueError("建议的调查快照不一致")
        key = EntryKey.deserialize(first["entry_key"])
        original, translation = _field(rows, "original"), _field(rows, "translation")
        if key.original is not None and key.original != original:
            raise ValueError("建议词条身份与调查原文不符")
        return first, key, original, translation
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("建议材料不完整") from exc


def validate_suggestion(finding, *, request_id, revision, dispatch_id, run_id) -> None:
    """Apply the same baseline checks at child completion as when reviewing saved material."""
    _verified_parts(
        finding,
        {
            "request_id": request_id,
            "revision": revision,
            "dispatch_id": dispatch_id,
            "run_id": run_id,
        },
    )


def extract_suggestion(material, *, index: int, version: int, item_ids: tuple[str, ...]) -> Suggestion | None:
    """Parse one finding from verified material. Plain observations do not imply edits."""
    if type(index) is not int or not 0 <= index < len(material["findings"]):
        raise ValueError("调查发现引用越界")
    finding = material["findings"][index]
    parts = _verified_parts(finding, material)
    if parts is None:
        return None
    first, key, original, translation = parts
    if translation == finding["suggestion"]:
        return None
    return Suggestion(
        source_id=first["source_id"],
        version=first["version"],
        entry_key=key,
        original=original,
        translation=translation,
        stage=first["stage"],
        context=first["context"],
        entry_revision=first["entry_revision"],
        suggestion=finding["suggestion"],
        reasons=(finding["reason"],),
        refs=({"run_id": material["run_id"], "version": version, "index": index},),
        item_ids=item_ids,
    )


def aggregate_suggestions(candidates: Iterable[Suggestion]) -> tuple[Suggestion, ...]:
    """Merge matching answers only within the exact same source, identity and baseline."""
    groups = {}
    for candidate in candidates:
        alternatives = groups.setdefault(candidate.baseline, {})
        previous = alternatives.get(candidate.suggestion)
        if previous is not None:
            candidate = replace(
                previous,
                reasons=tuple(dict.fromkeys((*previous.reasons, *candidate.reasons))),
                refs=previous.refs + tuple(ref for ref in candidate.refs if ref not in previous.refs),
                item_ids=tuple(dict.fromkeys((*previous.item_ids, *candidate.item_ids))),
            )
        alternatives[candidate.suggestion] = candidate
    return tuple(
        replace(candidate, conflict=len(alternatives) > 1)
        for alternatives in groups.values()
        for candidate in alternatives.values()
    )
