# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

"""Request-scoped LLM reasoning intent, capability cache and probing."""

from .capability import (
    ReasoningCapability,
    ReasoningCapabilityKey,
    ReasoningCapabilityStatus,
    ReasoningIntent,
    ReasoningRequestPatch,
)
from .manager import ReasoningCapabilityManager, get_default_reasoning_manager as get_default_reasoning_manager
from .scoped_client import ReasoningScopedLLMClient, with_reasoning_intent
from .store import ReasoningCapabilityStore

__all__ = [
    "ReasoningCapability",
    "ReasoningCapabilityKey",
    "ReasoningCapabilityManager",
    "ReasoningCapabilityStatus",
    "ReasoningCapabilityStore",
    "ReasoningIntent",
    "ReasoningRequestPatch",
    "ReasoningScopedLLMClient",
    "with_reasoning_intent",
]
