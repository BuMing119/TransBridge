# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Candidate-only post-process stage adapters.

Each stage consumes and returns :class:`PostProcessCandidate` values with an
explicit phase name and typed diagnostics.  The legacy GUI checker classes are
wrapped through a minimal read-only entry view (explicit input fields), while
refine/polish/arbitrate are driven through a small transport-neutral LLM port
so controlled HTTP servers can prove the chain without a GUI.
"""

from .assembly import build_http_postprocess_stages
from .checker import CheckerStage
from .client_port import LlmClientPostProcessPort
from .http_port import OpenAiPostProcessHttpPort
from .llm_contract import (
    PostProcessLlmError,
    PostProcessLlmPhase,
    PostProcessLlmPort,
    PostProcessLlmRequest,
    PostProcessLlmResponse,
)
from .llm_stage import LlmPostProcessStage

__all__ = [
    "PostProcessLlmPhase",
    "PostProcessLlmRequest",
    "PostProcessLlmResponse",
    "PostProcessLlmError",
    "PostProcessLlmPort",
    "OpenAiPostProcessHttpPort",
    "LlmClientPostProcessPort",
    "CheckerStage",
    "LlmPostProcessStage",
    "build_http_postprocess_stages",
]
