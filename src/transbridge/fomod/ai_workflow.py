# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Bind plugin and installer inference to one FOMOD run's workflow settings."""

import copy


def freeze_workflow(config):
    if config is None:
        return None
    from transbridge.config.llm import LLMConfig, workflow_config

    # Legacy pipeline ports also support injected, already resolved settings.
    return workflow_config(config) if isinstance(config, LLMConfig) else config


def config_for_locale(config, target_locale: str | None):
    if target_locale is None or getattr(config, "target_lang", None) == target_locale:
        return config
    cloned = copy.copy(config)
    cloned.target_lang = target_locale
    return cloned


def installer_client(config, cancellation):
    from transbridge.infra.llm_client import create_llm_client
    from transbridge.infra.llm_reasoning import ReasoningIntent, with_reasoning_intent

    client = with_reasoning_intent(create_llm_client(config), config, ReasoningIntent.PREFER_DIRECT)
    if callable(getattr(type(client), "with_cancel_event", None)):
        return client.with_cancel_event(cancellation)
    return client
