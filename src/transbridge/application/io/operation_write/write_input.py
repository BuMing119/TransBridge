# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path

from transbridge.converter.translation_entry import TranslationEntry

from ..mutation import EntrySnapshot
from .plan import HydratedWriteDraft


def translation_entries(
    entries: tuple[EntrySnapshot | TranslationEntry, ...],
) -> tuple[TranslationEntry, ...]:
    output = []
    for item in entries:
        if isinstance(item, TranslationEntry):
            output.append(replace(item))
            continue
        output.append(
            TranslationEntry(
                id=item.legacy_id,
                key=item.entry_key.local_key,
                original=item.original,
                translation=item.translation,
                stage=item.stage,
                context=item.context,
                entry_key=item.entry_key,
                external_refs=item.external_refs,
                revision=item.revision,
                provenance=item.provenance,
                metadata=item.metadata,
                string_id=item.string_id,
            )
        )
    return tuple(output)


def write_digest(
    draft: HydratedWriteDraft,
    *,
    entries: tuple[TranslationEntry, ...] | None = None,
    projection_identity: str | None = None,
) -> str:
    frozen_entries = translation_entries(draft.entries) if entries is None else entries
    payload = {
        "source": draft.source_snapshot.sha256,
        "format": draft.format_id.value,
        "target": str(Path(draft.target_path).resolve(strict=False)) if draft.target_path.strip() else "",
        "variant_revision": draft.variant_revision,
        "conflict": draft.conflict_policy.value,
        "backup": draft.backup_policy.value,
        "options": list(draft.options),
        "terminology_profile_projection": projection_identity,
        "entries": [
            {
                "key": entry.identity.serialize(),
                "revision": entry.revision.value,
                "original": entry.original,
                "translation": entry.translation,
                "stage": entry.stage,
                "string_id": entry.string_id,
            }
            for entry in frozen_entries
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()
