# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

"""Provider-specific LLM reasoning controls."""

from .anthropic import (
    AnthropicReasoningProtocolMixin,
    anthropic_reasoning_patch,
    detect_anthropic_reasoning_capability,
    is_anthropic_reasoning_rejection,
)
from .openai import (
    OpenAIReasoningProtocolMixin,
    detect_openai_reasoning_capability,
    is_openai_reasoning_rejection,
    openai_reasoning_patch,
)

__all__ = [
    "OpenAIReasoningProtocolMixin",
    "detect_openai_reasoning_capability",
    "openai_reasoning_patch",
    "is_openai_reasoning_rejection",
    "AnthropicReasoningProtocolMixin",
    "detect_anthropic_reasoning_capability",
    "anthropic_reasoning_patch",
    "is_anthropic_reasoning_rejection",
]
