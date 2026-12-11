# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Immutable variant snapshot, legacy decoding and persistence projection."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
import json
import re
from typing import Any

from transbridge.application.io.identity import (
    EntryKey,
    EntryRevision,
    ExternalEntryRef,
    Provenance,
    SourceNamespace,
)
from transbridge.application.io.stage_policy import Stage

from ..deferred_variant_rows import DeferredVariantRows
from ..ids import VariantRef
from ..models import SCHEMA_VERSION, SchemaEnvelope, VariantDto

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class SourceFingerprint:
    namespace: SourceNamespace
    sha256: str | None

    def __post_init__(self) -> None:
        if self.sha256 is not None and not _SHA256.fullmatch(self.sha256):
            raise ValueError("source fingerprint must be a lowercase SHA-256 digest")

    def to_dict(self) -> dict[str, str | None]:
        return {"namespace": self.namespace.value, "sha256": self.sha256}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SourceFingerprint:
        value = data.get("sha256")
        return cls(SourceNamespace(str(data["namespace"])), None if value is None else str(value))


@dataclass(frozen=True, slots=True)
class VariantEntryState:
    entry_key: EntryKey
    translation: str = ""
    stage: Stage = Stage.UNTRANSLATED
    labels: tuple[str, ...] = ()
    provenance: tuple[Provenance, ...] = ()
    revision: EntryRevision = EntryRevision()
    tombstone: bool = False
    inferred_fields: tuple[str, ...] = ()
    external_refs: tuple[ExternalEntryRef, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.translation, str):
            raise TypeError("variant translation must be a string")
        stage = Stage.from_value(self.stage)
        if stage is None:
            raise ValueError("variant stage must be one of the supported wire values")
        labels = tuple(sorted(self.labels))
        if len(set(labels)) != len(labels) or any(not label for label in labels):
            raise ValueError("variant labels must be unique non-empty strings")
        revision = self.revision if isinstance(self.revision, EntryRevision) else EntryRevision(self.revision)
        external_refs = tuple(self.external_refs)
        if len({item.index_key for item in external_refs}) != len(external_refs):
            raise ValueError("variant external_refs must not contain duplicate identities")
        inferred = tuple(sorted(set(self.inferred_fields)))
        object.__setattr__(self, "stage", stage)
        object.__setattr__(self, "labels", labels)
        object.__setattr__(self, "provenance", tuple(self.provenance))
        object.__setattr__(self, "external_refs", external_refs)
        object.__setattr__(self, "revision", revision)
        object.__setattr__(self, "inferred_fields", inferred)

    def to_dict(self) -> dict[str, Any]:
        return {
            "entry_key": self.entry_key.to_dict(),
            "translation": self.translation,
            "stage": self.stage.value,
            "labels": list(self.labels),
            "provenance": [item.to_dict() for item in self.provenance],
            "external_refs": [item.to_dict() for item in self.external_refs],
            "revision": self.revision.value,
            "tombstone": self.tombstone,
            "inferred_fields": list(self.inferred_fields),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> VariantEntryState:
        entry_key = data.get("entry_key")
        if not isinstance(entry_key, dict):
            raise ValueError("variant entry_key must be an object")
        inferred_fields = tuple(str(value) for value in data.get("inferred_fields", ()))
        if "external_refs" not in data:
            inferred_fields = (*inferred_fields, "external_refs")
        return cls(
            entry_key=EntryKey.from_dict(entry_key),
            translation=str(data.get("translation", "")),
            stage=int(data.get("stage", Stage.UNTRANSLATED.value)),
            labels=tuple(str(value) for value in data.get("labels", ())),
            provenance=tuple(Provenance.from_dict(value) for value in data.get("provenance", ())),
            external_refs=tuple(ExternalEntryRef.from_dict(value) for value in data.get("external_refs", ())),
            revision=EntryRevision(data.get("revision", 0)),
            tombstone=bool(data.get("tombstone", False)),
            inferred_fields=inferred_fields,
        )


@dataclass(frozen=True, slots=True)
class SourceBaseline:
    fingerprint: SourceFingerprint
    entries: tuple[VariantEntryState, ...]

    def __post_init__(self) -> None:
        if self.fingerprint.sha256 is None:
            raise ValueError("a materialized source baseline requires a verified fingerprint")
        keys = [entry.entry_key for entry in self.entries]
        if len(set(keys)) != len(keys):
            raise ValueError("source baseline contains duplicate EntryKeys")
        if any(key.namespace != self.fingerprint.namespace for key in keys):
            raise ValueError("source baseline entries must belong to its namespace")


@dataclass(frozen=True, slots=True)
class VariantSnapshot:
    ref: VariantRef
    source_fingerprints: tuple[SourceFingerprint, ...]
    entries: tuple[VariantEntryState, ...] | DeferredVariantRows
    revision: int = 0
    label_library: tuple[tuple[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 0:
            raise ValueError("variant snapshot revision must be a non-negative integer")
        namespaces = [item.namespace for item in self.source_fingerprints]
        namespace_set = set(namespaces)
        if len(namespace_set) != len(namespaces):
            raise ValueError("variant snapshot contains duplicate source namespaces")
        if isinstance(self.entries, tuple):
            keys = [entry.entry_key for entry in self.entries]
            if len(set(keys)) != len(keys):
                raise ValueError("variant snapshot contains duplicate EntryKeys")
            if any(key.namespace not in namespace_set for key in keys):
                raise ValueError("variant entry namespace is not declared by the snapshot")
            object.__setattr__(self, "entries", tuple(sorted(self.entries, key=lambda x: x.entry_key)))
        frozen_library = tuple(sorted((str(key), _freeze_json(value)) for key, value in self.label_library))
        object.__setattr__(
            self, "source_fingerprints", tuple(sorted(self.source_fingerprints, key=lambda x: x.namespace))
        )
        object.__setattr__(self, "label_library", frozen_library)

    def to_dto(self) -> VariantDto:
        translations: dict[str, str] = {}
        labels: dict[str, list[str]] = {}
        states = (
            self.entries if isinstance(self.entries, tuple) else tuple(sorted(self.entries, key=lambda e: e.entry_key))
        )
        for entry in states:
            compatibility_key = _compatibility_key(entry.entry_key)
            translations[compatibility_key] = entry.translation
            labels[compatibility_key] = list(entry.labels)
        data = {
            "project_id": self.ref.project_id.value,
            "translations": translations,
            "labels": labels,
            "label_library": self.label_library_data(),
            "source_fingerprints": [item.to_dict() for item in self.source_fingerprints],
            "entries": [entry.to_dict() for entry in states],
            "snapshot_revision": self.revision,
        }
        return VariantDto(SchemaEnvelope(SCHEMA_VERSION, self.ref.kind, self.ref.identity.value, self.revision, data))

    def label_library_data(self) -> dict[str, Any]:
        """Copy label metadata without serializing the Variant's entries."""
        return {key: _thaw_json(value) for key, value in self.label_library}

    @classmethod
    def from_dto(cls, dto: VariantDto, ref: VariantRef | None = None) -> VariantSnapshot:
        envelope = dto.envelope
        resolved_ref = ref
        if resolved_ref is None:
            from ..ids import ProjectId, VariantId

            resolved_ref = VariantRef(VariantId(envelope.identity), ProjectId(str(envelope.data["project_id"])))
        if envelope.identity != resolved_ref.identity.value:
            raise ValueError("variant DTO identity does not match its reference")
        data = envelope.data
        fingerprints = tuple(SourceFingerprint.from_dict(item) for item in data.get("source_fingerprints", ()))
        entries = tuple(VariantEntryState.from_dict(item) for item in data.get("entries", ()))
        if not fingerprints and not entries and (data.get("translations") or data.get("labels")):
            fingerprints, entries = _read_legacy_compatibility_state(data)
        library = tuple((str(key), value) for key, value in (data.get("label_library") or {}).items())
        return cls(
            resolved_ref,
            fingerprints,
            entries,
            int(data.get("snapshot_revision", envelope.revision)),
            library,
        )


def collect_variant_snapshot(
    ref: VariantRef,
    entries: Iterable[Any],
    source_fingerprints: Iterable[SourceFingerprint],
    *,
    entry_labels: Mapping[EntryKey | str, Iterable[str]] | None = None,
    label_library: Mapping[str, Any] | None = None,
    revision: int = 0,
    tombstones: Iterable[EntryKey] = (),
) -> VariantSnapshot:
    """Collect a complete snapshot without consulting an older cache."""

    labels = entry_labels or {}
    tombstone_set = set(tombstones)
    states: list[VariantEntryState] = []
    for entry in entries:
        key = entry.identity
        entry_label_values = labels.get(key, labels.get(key.local_key, ()))
        states.append(
            VariantEntryState(
                key,
                entry.translation,
                entry.stage,
                tuple(entry_label_values),
                tuple(entry.provenance),
                entry.revision,
                key in tombstone_set,
                external_refs=tuple(entry.external_refs),
            )
        )
    return VariantSnapshot(
        ref,
        tuple(source_fingerprints),
        tuple(states),
        revision,
        tuple((str(key), value) for key, value in (label_library or {}).items()),
    )


def _compatibility_key(key: EntryKey) -> str:
    return key.local_key if key.namespace == SourceNamespace.legacy() and key.original is None else key.serialize()


def _freeze_json(value: Any) -> Any:
    if isinstance(value, (_FrozenObject, _FrozenArray)):
        return value
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("label library values must be finite JSON values") from exc
    if isinstance(value, dict):
        return _FrozenObject(tuple(sorted((str(key), _freeze_json(item)) for key, item in value.items())))
    if isinstance(value, list):
        return _FrozenArray(tuple(_freeze_json(item) for item in value))
    return deepcopy(value)


def _thaw_json(value: Any) -> Any:
    if isinstance(value, _FrozenObject):
        return {key: _thaw_json(item) for key, item in value.items}
    if isinstance(value, _FrozenArray):
        return [_thaw_json(item) for item in value.items]
    return deepcopy(value)


@dataclass(frozen=True, slots=True)
class _FrozenObject:
    items: tuple[tuple[str, Any], ...]


@dataclass(frozen=True, slots=True)
class _FrozenArray:
    items: tuple[Any, ...]


def _read_legacy_compatibility_state(
    data: Mapping[str, Any],
) -> tuple[tuple[SourceFingerprint, ...], tuple[VariantEntryState, ...]]:
    namespace = SourceNamespace.legacy()
    translations = data.get("translations") or {}
    labels = data.get("labels") or {}
    entries = tuple(
        VariantEntryState(
            EntryKey(namespace, str(key)),
            str(translations.get(key, "")),
            Stage.TRANSLATED if translations.get(key, "") else Stage.UNTRANSLATED,
            tuple(str(value) for value in labels.get(key, ())),
            inferred_fields=("provenance", "revision", "stage"),
        )
        for key in sorted(set(translations) | set(labels))
    )
    return (SourceFingerprint(namespace, None),), entries
