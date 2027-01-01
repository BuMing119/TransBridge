"""Isolated assistant settings with credentials indexed by their actual storage reference."""

from transbridge.config.paratranz_credentials import CredentialStorageError, SecretStoreCapability
from transbridge.config.repository import ConfigRepository


class PresetCredentials:
    capability = SecretStoreCapability(True, True)

    def __init__(self):
        self.values = {}
        self.fail_write = False

    def get(self, reference):
        return self.values.get(reference)

    def set(self, reference, value):
        if self.fail_write:
            raise CredentialStorageError("test storage failed")
        self.values[reference] = value

    def delete(self, reference):
        self.values.pop(reference, None)


def preset_repository(tmp_path):
    return ConfigRepository(
        tmp_path / "transbridge.ini", legacy_path=tmp_path / "legacy.ini", credential_store=PresetCredentials()
    )


def investigation_presets(tmp_path, *, shared=False, window=16384):
    from transbridge.config.model_presets import ModelPreset, ModelPresetStore

    store = ModelPresetStore(preset_repository(tmp_path), environment={"TRANSBRIDGE_LLM_API_KEY": "global-only"})
    for name, model, purpose, account in (
        ("快速", "quick-test", "适合低成本术语检查", "a"),
        ("精校", "proof-test", "适合语气与上下文", "a" if shared else "b"),
        ("私人", "private-test", "不可公开", "private"),
    ):
        store.save(
            ModelPreset(
                name=name,
                model=model,
                purpose=purpose,
                account=account,
                max_concurrent=1,
                assistant_context_window=window if name == "精校" else 16384,
                max_output_tokens=192,
                base_url=f"https://{account}.test/v1",
                allow_subtasks=name != "私人",
            ),
            api_key=f"local-only-{account}",
            default=name == "精校",
            expected_revision=store.load().revision,
        )
    return store
