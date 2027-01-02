# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Freeze existing AI settings for an explicitly requested position judgment."""

from contextlib import contextmanager
from dataclasses import dataclass, field

from transbridge.application.translation.ai_request_budget import AiRequestBudget
from transbridge.infra.limited_llm_client import LimitedLLMClient
from transbridge.infra.llm_reasoning import ReasoningIntent, with_reasoning_intent
from transbridge.infra.terminology_occurrence_aligner import TerminologyOccurrenceAligner
from transbridge.infra.token_counting import TiktokenContentTokenCounter


def prepare_alignment(*, config_loader=None, client_factory=None):
    from transbridge.infra.llm_client import create_llm_client

    from .terminology_model import prepare_terminology_model

    config = prepare_terminology_model(config_loader, purpose="AI 定位")
    if config.provider != "codex" and not config.base_url.strip():
        raise ValueError("AI 定位需要服务地址，请在设置 → AI 服务中配置。")
    return PreparedAlignment(config, client_factory or create_llm_client)


@dataclass(frozen=True, slots=True)
class PreparedAlignment:
    _config: object = field(repr=False)
    _client_factory: object = field(repr=False)

    @property
    def display_label(self):
        return f"{self._config.provider} / {self._config.model}"

    @contextmanager
    def open(self):
        raw = self._client_factory(self._config)
        try:
            client = LimitedLLMClient(
                with_reasoning_intent(raw, self._config, ReasoningIntent.PREFER_DIRECT),
                AiRequestBudget(self._config.max_concurrent),
            )
            yield TerminologyOccurrenceAligner(
                client,
                max_input_tokens=self._config.max_tokens_per_batch,
                max_output_tokens=self._config.max_output_tokens,
                token_counter=TiktokenContentTokenCounter(self._config.model),
                max_concurrent=self._config.max_concurrent,
            )
        finally:
            close = getattr(raw, "close", None)
            if close is not None:
                close()


__all__ = ["PreparedAlignment", "prepare_alignment"]
