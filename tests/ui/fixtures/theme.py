"""Snapshots for themed widget tests."""

from transbridge.ui.foundation.builtins import DEFAULT_THEME_ID, create_builtin_registry
from transbridge.ui.foundation.model import ThemeScheme
from transbridge.ui.foundation.qt_palette import compile_palette
from transbridge.ui.foundation.theme_service import ThemeSnapshot


def snapshot(scheme: ThemeScheme, revision: int) -> ThemeSnapshot:
    definition = create_builtin_registry().resolve(DEFAULT_THEME_ID, scheme)
    return ThemeSnapshot(
        revision=revision,
        provider_id=definition.manifest.provider_id,
        theme_id=definition.manifest.theme_id,
        effective_scheme=scheme,
        fingerprint=definition.fingerprint,
        tokens=definition.tokens,
        palette=compile_palette(definition),
        cache_namespace=f"ui-test:{definition.fingerprint[:16]}",
    )
