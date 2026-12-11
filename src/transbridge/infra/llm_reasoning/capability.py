# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
import hashlib
import json
from urllib.parse import urlsplit, urlunsplit

from transbridge.infra.llm_request_config import resolve_anthropic_endpoint

_PROBE_VERSION = 2


class ReasoningIntent(StrEnum):
    """Workflow intent; providers decide how (or whether) it can be expressed."""

    INHERIT = "inherit"
    PREFER_DIRECT = "prefer_direct"
    PREFER_LOW = "prefer_low"


class ReasoningCapabilityStatus(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    INDETERMINATE = "indeterminate"


@dataclass(frozen=True, slots=True)
class ReasoningCapabilityKey:
    protocol: str
    base_url: str
    model: str
    probe_version: int = _PROBE_VERSION

    @classmethod
    def from_config(cls, config: object) -> ReasoningCapabilityKey:
        protocol = str(getattr(config, "provider", "openai_compatible") or "openai_compatible").strip().lower()
        base_url = str(getattr(config, "base_url", "") or "")
        if protocol == "anthropic":
            base_url = resolve_anthropic_endpoint(base_url)
        return cls(
            protocol=protocol,
            base_url=_normalize_base_url(base_url),
            model=str(getattr(config, "model", "") or "").strip(),
        )

    @property
    def digest(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, ensure_ascii=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ReasoningCapability:
    status: ReasoningCapabilityStatus
    direct_mechanism: str = ""
    low_mechanism: str = ""
    detected_at: str = ""

    @classmethod
    def supported(cls, mechanism: str) -> ReasoningCapability:
        return cls(
            ReasoningCapabilityStatus.SUPPORTED,
            direct_mechanism=mechanism,
            low_mechanism=mechanism if mechanism == "reasoning_effort" else "",
            detected_at=utc_now(),
        )

    @classmethod
    def supported_controls(cls, *, direct: str = "", low: str = "") -> ReasoningCapability:
        if not direct and not low:
            raise ValueError("at least one reasoning control mechanism is required")
        return cls(
            ReasoningCapabilityStatus.SUPPORTED,
            direct_mechanism=direct,
            low_mechanism=low,
            detected_at=utc_now(),
        )

    @classmethod
    def unsupported(cls) -> ReasoningCapability:
        return cls(ReasoningCapabilityStatus.UNSUPPORTED, detected_at=utc_now())

    @classmethod
    def indeterminate(cls) -> ReasoningCapability:
        return cls(ReasoningCapabilityStatus.INDETERMINATE, detected_at=utc_now())


@dataclass(frozen=True, slots=True)
class ReasoningRequestPatch:
    """Provider-ready request fields selected from a proven capability."""

    mechanism: str
    standard: dict[str, object]
    extra_body: dict[str, object]


def _normalize_base_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return value.lower()
    if not parsed.scheme or not parsed.netloc:
        return value.lower()
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", ""))


def utc_now() -> str:
    return datetime.now(UTC).isoformat()
