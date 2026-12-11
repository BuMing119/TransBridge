# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Versioned wire format for cached terminology build inputs and results."""

import json
from typing import Any

from transbridge.application.io.identity import EntryKey
from transbridge.application.io.stage_policy import Stage

from .build import SourceBuildRecord, SourceBuildStatus
from .corpus import CorpusEntry, SourceCorpusFragment
from .identity import BUILD_KEY_SCHEMA, RelationComponentDigest
from .models import BilingualEvidence, BuildResultRef, ExtractionMethod, LlmExtractionStatus, TermCandidate, TermScope
from .reducer import LogicalTerminologyFragment

PARSE_CACHE_SCHEMA = "terminology.parse-cache.v1"
EXTRACTION_CACHE_SCHEMA = "terminology.extraction-cache.v1"
BUILD_CACHE_SCHEMA = "terminology.build-cache.v2"


def encode_parse_cache(
    key: str,
    fragment: SourceCorpusFragment,
    record: SourceBuildRecord,
) -> bytes:
    return _json_bytes({
        "schema": PARSE_CACHE_SCHEMA,
        "key": key,
        "fragment": _fragment_to_dict(fragment),
        "record": _record_to_dict(record),
    })


def decode_parse_cache(payload: bytes, key: str) -> tuple[SourceCorpusFragment, SourceBuildRecord]:
    value = _read_payload(payload, PARSE_CACHE_SCHEMA)
    if value["key"] != key:
        raise ValueError("parse cache key mismatch")
    return _fragment_from_dict(value["fragment"]), _record_from_dict(value["record"])


def encode_component_cache(
    component: RelationComponentDigest,
    fragment: LogicalTerminologyFragment,
    records: tuple[SourceBuildRecord, ...],
) -> bytes:
    return _json_bytes({
        "schema": EXTRACTION_CACHE_SCHEMA,
        "component_digest": component.digest,
        "component_id": component.component_id,
        "source_ids": component.source_ids,
        "fragment": _logical_to_dict(fragment),
        "records": [_record_to_dict(item) for item in records],
    })


def decode_component_cache(
    payload: bytes,
    component: RelationComponentDigest,
) -> tuple[LogicalTerminologyFragment, tuple[SourceBuildRecord, ...]]:
    value = _read_payload(payload, EXTRACTION_CACHE_SCHEMA)
    if value["component_digest"] != component.digest or value["component_id"] != component.component_id:
        raise ValueError("extraction component cache identity mismatch")
    if tuple(value["source_ids"]) != component.source_ids:
        raise ValueError("extraction component source set mismatch")
    fragment = _logical_from_dict(value["fragment"])
    records = tuple(_record_from_dict(item) for item in value["records"])
    if fragment.component_id != component.component_id:
        raise ValueError("logical fragment component identity mismatch")
    return fragment, records


def _fragment_to_dict(fragment: SourceCorpusFragment) -> dict[str, Any]:
    return {
        "source_id": fragment.source_id,
        "format_id": fragment.format_id,
        "fingerprint": fragment.fingerprint,
        "plugin_scope": fragment.plugin_scope,
        "entries": [
            {
                "entry_key": item.entry_key.to_dict(),
                "original": item.original,
                "translation": item.translation,
                "stage": item.stage.value,
                "context": item.context,
                "from_current_variant": item.from_current_variant,
            }
            for item in fragment.entries
        ],
    }


def _fragment_from_dict(value: dict[str, Any]) -> SourceCorpusFragment:
    return SourceCorpusFragment(
        str(value["source_id"]),
        str(value["format_id"]),
        str(value["fingerprint"]),
        tuple(
            CorpusEntry(
                EntryKey.from_dict(item["entry_key"]),
                str(item["original"]),
                str(item["translation"]),
                Stage(int(item["stage"])),
                str(item["context"]),
                bool(item["from_current_variant"]),
            )
            for item in value["entries"]
        ),
        None if value.get("plugin_scope") is None else str(value["plugin_scope"]),
    )


def _record_to_dict(record: SourceBuildRecord) -> dict[str, Any]:
    return {
        "source_id": record.source_id,
        "format_id": record.format_id,
        "adapter_id": record.adapter_id,
        "adapter_version": record.adapter_version,
        "status": record.status.value,
        "entry_count": record.entry_count,
        "diagnostics": record.diagnostics,
    }


def _record_from_dict(value: dict[str, Any]) -> SourceBuildRecord:
    return SourceBuildRecord(
        str(value["source_id"]),
        str(value["format_id"]),
        str(value["adapter_id"]),
        str(value["adapter_version"]),
        SourceBuildStatus(str(value["status"])),
        int(value["entry_count"]),
        0.0,
        tuple(str(item) for item in value["diagnostics"]),
    )


def _logical_to_dict(fragment: LogicalTerminologyFragment) -> dict[str, Any]:
    return {
        "component_id": fragment.component_id,
        "evidence": [_evidence_to_dict(item) for item in fragment.evidence],
        "candidates": [_candidate_to_dict(item) for item in fragment.candidates],
        "excluded_reasons": fragment.excluded_reasons,
        "diagnostics": fragment.diagnostics,
        "llm_status": fragment.llm_status.value,
    }


def _logical_from_dict(value: dict[str, Any]) -> LogicalTerminologyFragment:
    return LogicalTerminologyFragment(
        str(value["component_id"]),
        tuple(_evidence_from_dict(item) for item in value["evidence"]),
        tuple(_candidate_from_dict(item) for item in value["candidates"]),
        tuple((str(key), int(count)) for key, count in value["excluded_reasons"]),
        tuple(str(item) for item in value["diagnostics"]),
        LlmExtractionStatus(str(value["llm_status"])),
    )


def _evidence_to_dict(item: BilingualEvidence) -> dict[str, Any]:
    return {field: getattr(item, field) for field in item.__dataclass_fields__}


def _evidence_from_dict(value: dict[str, Any]) -> BilingualEvidence:
    return BilingualEvidence(
        evidence_id=str(value["evidence_id"]),
        project_id=str(value["project_id"]),
        variant_id=str(value["variant_id"]),
        source_chain=tuple(str(item) for item in value["source_chain"]),
        namespace=str(value["namespace"]),
        entry_key=str(value["entry_key"]),
        original=str(value["original"]),
        translation=str(value["translation"]),
        source_format=str(value["source_format"]),
        source_fingerprint=str(value["source_fingerprint"]),
        context=str(value["context"]),
        stage=str(value["stage"]),
        plugin_scope=None if value.get("plugin_scope") is None else str(value["plugin_scope"]),
        from_current_variant=bool(value["from_current_variant"]),
    )


def _candidate_to_dict(item: TermCandidate) -> dict[str, Any]:
    return {
        "candidate_id": item.candidate_id,
        "original": item.original,
        "translation": item.translation,
        "normalized_original": item.normalized_original,
        "normalized_translation": item.normalized_translation,
        "evidence_ids": item.evidence_ids,
        "scope": {"kind": item.scope.kind.value, "plugin_id": item.scope.plugin_id},
        "extraction_method": item.extraction_method.value,
        "algorithm_version": item.algorithm_version,
    }


def _candidate_from_dict(value: dict[str, Any]) -> TermCandidate:
    scope = value["scope"]
    return TermCandidate(
        str(value["candidate_id"]),
        str(value["original"]),
        str(value["translation"]),
        str(value["normalized_original"]),
        str(value["normalized_translation"]),
        tuple(str(item) for item in value["evidence_ids"]),
        TermScope(scope["kind"], scope.get("plugin_id")),
        ExtractionMethod(str(value["extraction_method"])),
        str(value["algorithm_version"]),
    )


def _json_bytes(value: dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def _read_payload(payload: bytes, schema: str) -> dict[str, Any]:
    value = json.loads(payload)
    if not isinstance(value, dict) or value.get("schema") != schema:
        raise ValueError("cache payload schema mismatch")
    return value


def read_cached_build_ref(data: bytes, key: str) -> BuildResultRef:
    payload = _read_payload(data, BUILD_CACHE_SCHEMA)
    if payload["exact_build_key"] != key or payload["input_schema"] != BUILD_KEY_SCHEMA:
        raise ValueError("cached build baseline does not match the current input")
    return BuildResultRef(str(payload["result_build_key"]), str(payload["content_digest"]))


def encode_build_ref(key: str, ref: BuildResultRef) -> bytes:
    return _json_bytes({
        "schema": BUILD_CACHE_SCHEMA,
        "input_schema": BUILD_KEY_SCHEMA,
        "exact_build_key": key,
        "result_build_key": ref.build_key,
        "content_digest": ref.content_digest,
    })
