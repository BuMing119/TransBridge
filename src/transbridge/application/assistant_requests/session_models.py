# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Session-local selection for future messages, independent of admitted turns."""

from dataclasses import dataclass, replace

from .models import ModelBinding, RequestError


@dataclass(frozen=True)
class SessionModels:
    choices: tuple[ModelBinding, ...]
    selected: ModelBinding | None
    version: int
    explicit: bool

    @property
    def available(self):
        return self.selected is not None and self.selected in self.choices

    def capture(self):
        if self.available or (not self.explicit and self.selected is None):
            return self.selected
        raise RequestError("MODEL_UNAVAILABLE", "请在输入框选择可用的主模型。")


def select_model(service, context, models: SessionModels, choice: ModelBinding) -> SessionModels:
    if choice not in models.choices:
        raise RequestError("MODEL_UNAVAILABLE", "所选模型已不可用，请重新选择。")

    def change(state):
        version = state.get("selected_model_version", 0)
        if version != models.version or state.get("session_tombstone"):
            raise RequestError("MODEL_SELECTION_CHANGED", "会话的主模型已更改，请重新选择。")
        state["selected_model"] = choice.to_dict()
        state["selected_model_version"] = version + 1

    service.transact(context, change)
    return replace(models, selected=choice, version=models.version + 1)


def load_models(service, context, catalog, *, preview=None) -> SessionModels:
    state = service.state(context) if preview is None else preview
    choices = tuple(ModelBinding.capture(choice) for choice in catalog.choices)
    saved = ModelBinding.from_dict(state.get("selected_model"))
    version = state.get("selected_model_version", 0)
    target = saved.preset_id if saved else catalog.default_id
    selected = next((choice for choice in choices if choice.preset_id == target), None)
    if saved and (not selected or replace(saved, name=selected.name) != selected):
        # A renamed preset keeps its identity. An edited endpoint needs explicit reselection.
        selected = saved
    models = SessionModels(choices, selected, version, catalog.explicit)
    if preview is None and selected and not saved:
        return select_model(service, context, models, selected)
    return models
