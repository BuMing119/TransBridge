# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import replace
import hashlib

from transbridge.application.io.identity import SourceNamespace

from ..identity import build_key, canonical_digest
from ..input_capture import BuildInputSnapshot, CapturedSource

PARSE_KEY_SCHEMA = "terminology.parse-key.v1"

EXTRACTION_KEY_SCHEMA = "terminology.extraction-key.v1"

RELATION_COMPONENT_SCHEMA = "terminology.relation-component.v1"

COMPONENT_VARIANT_SCHEMA = "terminology.component-variant.v1"


def exact_build_key(snapshot: BuildInputSnapshot, *, llm_enabled: bool) -> str:
    return build_key(snapshot_with_llm_mode(snapshot, llm_enabled=llm_enabled))


def snapshot_with_llm_mode(snapshot: BuildInputSnapshot, *, llm_enabled: bool) -> BuildInputSnapshot:
    if not llm_enabled:
        return snapshot
    mode_payload = f"{snapshot.config_digest}\0llm_enabled={int(llm_enabled)}".encode()
    return replace(snapshot, config_digest=hashlib.sha256(mode_payload).hexdigest())


def component_variant_digest(snapshot: BuildInputSnapshot, source_ids: tuple[str, ...]) -> str:
    namespaces = {SourceNamespace(f"project-source:{source_id}") for source_id in source_ids}
    return canonical_digest(
        {
            "source_fingerprints": [
                item.to_dict() for item in snapshot.variant_snapshot.source_fingerprints if item.namespace in namespaces
            ],
            "entries": [
                item.to_dict() for item in snapshot.variant_snapshot.entries if item.entry_key.namespace in namespaces
            ],
        },
        namespace=COMPONENT_VARIANT_SCHEMA,
    )


def parse_content_key(source: CapturedSource) -> str:
    return canonical_digest(
        {
            "schema": PARSE_KEY_SCHEMA,
            "source_id": source.registration.source_id,
            "fingerprint": source.lease.actual_fingerprint,
            "format_id": source.registration.format_id.value,
            "adapter_id": source.adapter_id,
            "adapter_version": source.adapter_version,
            "parse_options": dict(source.parse_options),
        },
        namespace=PARSE_KEY_SCHEMA,
    )
