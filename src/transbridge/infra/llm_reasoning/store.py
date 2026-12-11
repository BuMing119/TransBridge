# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import json
import logging
from pathlib import Path
import threading

from transbridge.config.paths import get_data_dir
from transbridge.persistence._utils import atomic_write_json

from .capability import (
    ReasoningCapability,
    ReasoningCapabilityKey,
    ReasoningCapabilityStatus,
    utc_now,
)

logger = logging.getLogger(__name__)

_SCHEMA_VERSION = 1

_STABLE_TTL_SECONDS = 30 * 24 * 60 * 60
_INDETERMINATE_TTL_SECONDS = 24 * 60 * 60


class ReasoningCapabilityStore:
    """Small versioned JSON cache containing no credentials or model content."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or Path(get_data_dir()) / "llm_reasoning_capabilities.json"
        self._lock = threading.RLock()
        self._loaded = False
        self._entries: dict[str, dict] = {}

    def get(self, key: ReasoningCapabilityKey) -> ReasoningCapability | None:
        with self._lock:
            self._load()
            record = self._entries.get(key.digest)
            if not isinstance(record, dict) or not self._matches_key(record, key):
                return None
            try:
                capability = ReasoningCapability(
                    ReasoningCapabilityStatus(str(record["status"])),
                    str(record.get("direct_mechanism", "")),
                    str(record.get("low_mechanism", "")),
                    str(record["detected_at"]),
                )
            except (KeyError, TypeError, ValueError):
                return None
            if not _is_fresh(capability):
                self._entries.pop(key.digest, None)
                self._persist()
                return None
            return capability

    def put(self, key: ReasoningCapabilityKey, capability: ReasoningCapability) -> None:
        with self._lock:
            self._load()
            self._entries[key.digest] = {
                "protocol": key.protocol,
                "endpoint_digest": _endpoint_digest(key.base_url),
                "model": key.model,
                "probe_version": key.probe_version,
                "status": capability.status.value,
                "direct_mechanism": capability.direct_mechanism,
                "low_mechanism": capability.low_mechanism,
                "detected_at": capability.detected_at or utc_now(),
            }
            self._persist()

    def delete(self, key: ReasoningCapabilityKey) -> None:
        with self._lock:
            self._load()
            if self._entries.pop(key.digest, None) is not None:
                self._persist()

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            document = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("LLM 思考能力缓存不可读，按空缓存处理: %s", exc)
            return
        if not isinstance(document, dict) or document.get("schema_version") != _SCHEMA_VERSION:
            return
        entries = document.get("entries")
        if isinstance(entries, dict):
            self._entries = {str(key): value for key, value in entries.items() if isinstance(value, dict)}

    def _persist(self) -> None:
        try:
            atomic_write_json(
                self._path,
                {
                    "schema_version": _SCHEMA_VERSION,
                    "entries": self._entries,
                },
            )
        except OSError as exc:
            logger.warning("LLM 思考能力缓存写入失败，本次仅使用内存结果: %s", exc)

    @staticmethod
    def _matches_key(record: dict, key: ReasoningCapabilityKey) -> bool:
        return all(
            record.get(field) == value
            for field, value in (
                ("protocol", key.protocol),
                ("endpoint_digest", _endpoint_digest(key.base_url)),
                ("model", key.model),
                ("probe_version", key.probe_version),
            )
        )


def _endpoint_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _is_fresh(capability: ReasoningCapability) -> bool:
    try:
        detected_at = datetime.fromisoformat(capability.detected_at)
        if detected_at.tzinfo is None:
            detected_at = detected_at.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return False
    ttl = (
        _INDETERMINATE_TTL_SECONDS
        if capability.status is ReasoningCapabilityStatus.INDETERMINATE
        else _STABLE_TTL_SECONDS
    )
    return 0 <= (datetime.now(UTC) - detected_at).total_seconds() <= ttl
