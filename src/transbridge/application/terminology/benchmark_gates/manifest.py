# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
from pathlib import Path
from typing import Any

from ..feature_gates import TERMINOLOGY_GATE_CHECK_IDS, GateCheck, GateCheckStatus
from .bundle import FORMAL_MANIFEST_SCHEMA_VERSION, FORMAL_PROFILE, FORMAL_WORKLOAD


def validate_manifest(value: Mapping[str, Any]) -> None:
    validate_digest_bound_object(value, FORMAL_MANIFEST_SCHEMA_VERSION, "formal manifest")
    if value.get("workload") != FORMAL_WORKLOAD or value.get("evidence", {}).get("profile") != FORMAL_PROFILE:
        raise ValueError("manifest is not formal benchmark evidence")
    if value.get("evidence", {}).get("gate_eligible") is not True:
        raise ValueError("single-scenario evidence contract is not eligible")
    if value.get("evidence", {}).get("eligibility_scope") != "single-scenario-evidence-contract-only":
        raise ValueError("manifest eligibility scope is missing")


def load_manifest(path: Path) -> Mapping[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("formal manifest must be an object")
    return value


def validate_digest_bound_object(value: Any, schema: int, label: str) -> None:
    if not isinstance(value, dict) or value.get("schema_version") != schema:
        raise ValueError(f"invalid {label} schema")
    digest = value.get("artifact_digest")
    unsigned = {key: item for key, item in value.items() if key != "artifact_digest"}
    if digest != object_digest(unsigned):
        raise ValueError(f"{label} digest mismatch")


def object_digest(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def metric_path(value: Any, *keys: str) -> Any:
    for key in keys:
        if not isinstance(value, Mapping):
            return None
        value = value.get(key)
    return value


def decode_additional_checks(value: Any) -> tuple[GateCheck, ...]:
    if not isinstance(value, list):
        raise ValueError("additional checks must be a list")
    checks: list[GateCheck] = []
    for item in value:
        if not isinstance(item, dict) or set(item) - {"check_id", "status", "detail"}:
            raise ValueError("invalid additional release check")
        check_id = str(item.get("check_id", ""))
        if check_id not in TERMINOLOGY_GATE_CHECK_IDS:
            raise ValueError(f"unknown additional release check: {check_id}")
        checks.append(GateCheck(check_id, GateCheckStatus(item.get("status")), str(item.get("detail", ""))))
    return tuple(checks)
