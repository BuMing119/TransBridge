# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""One admitted desktop turn, including provider retries and isolated summaries."""

from collections.abc import Callable
from dataclasses import dataclass, field

from transbridge.application.assistant_requests.models import ModelBinding
from transbridge.config.llm import LLMConfig
from transbridge.config.model_presets import ModelPresetError, ModelPresetStore
from transbridge.smart_assistant.agents.service_budget import account_budget
from transbridge.smart_assistant.main_model_client import MainModelClient
from transbridge.smart_assistant.service_readiness import service_availability


def resolve_model(store, reference):
    config = store.resolve(reference.preset_id, reference.revision, account_id=reference.account_id)
    if not service_availability(config).ready:
        raise ModelPresetError("所选模型不可用，请检查设置。")
    return config


@dataclass
class MainModel:
    reference: ModelBinding
    config: LLMConfig = field(repr=False)
    store: ModelPresetStore = field(repr=False)
    require_scope: Callable[[], None] = field(repr=False)
    outbound: object = field(repr=False)
    verify_material: Callable[[], None] | None = field(default=None, repr=False)

    def require_current(self):
        resolve_model(self.store, self.reference)
        self.require_scope()
        if self.verify_material:
            self.verify_material()

    def client(self, config):
        budget = account_budget(
            self.outbound, self.reference.account_id, self.config.max_concurrent, self.require_current
        )
        return MainModelClient(config, budget, self.reference.account_id)
