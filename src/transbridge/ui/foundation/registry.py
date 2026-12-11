# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Copy-on-write registration and lookup of validated themes."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from .model import (
    RegistrationResult,
    RegistrationStatus,
    ThemeDefinition,
    ThemeError,
    ThemeErrorCode,
    ThemeManifest,
    ThemeProvider,
    ThemeScheme,
    ValidationIssue,
)
from .theme_validation import ThemeValidationError, ThemeValidator, contrast_ratio as contrast_ratio


class ThemeRegistry:
    """Atomic registry of fully validated theme definitions."""

    def __init__(self, validator: ThemeValidator | None = None) -> None:
        self._validator = validator or ThemeValidator()
        self._providers: Mapping[str, ThemeProvider] = MappingProxyType({})
        self._themes: Mapping[tuple[str, ThemeScheme], ThemeDefinition] = MappingProxyType({})

    def register(self, provider: ThemeProvider) -> RegistrationResult:
        return self._register(provider, trusted_builtin=False)

    def _register_builtin(self, provider: ThemeProvider) -> RegistrationResult:
        return self._register(provider, trusted_builtin=True)

    def _register(self, provider: ThemeProvider, *, trusted_builtin: bool) -> RegistrationResult:
        try:
            manifest = provider.manifest()
        except Exception:  # noqa: BLE001 - provider details must not escape the registry boundary
            return _rejected(ThemeErrorCode.PROVIDER_FAILED, "theme provider manifest failed")

        provider_id = manifest.provider_id if isinstance(manifest, ThemeManifest) else None
        theme_id = manifest.theme_id if isinstance(manifest, ThemeManifest) else None
        try:
            self._validator.validate_manifest(manifest, trusted_builtin=trusted_builtin)
            definitions = tuple(
                self._validator.validate(
                    manifest,
                    provider.load(manifest.theme_id, scheme),
                    trusted_builtin=trusted_builtin,
                )
                for scheme in manifest.supported_schemes
            )
        except ThemeValidationError as exc:
            return RegistrationResult(
                status=RegistrationStatus.REJECTED,
                provider_id=provider_id,
                theme_id=theme_id,
                error_code=_primary_error(exc.issues),
                diagnostics=exc.issues,
            )
        except Exception:  # noqa: BLE001 - provider details must not escape the registry boundary
            return _rejected(ThemeErrorCode.PROVIDER_FAILED, "theme provider load failed", provider_id, theme_id)

        keys = tuple((definition.manifest.theme_id, definition.scheme) for definition in definitions)
        existing = tuple(self._themes.get(key) for key in keys)
        if all(
            item is not None and item.fingerprint == definition.fingerprint
            for item, definition in zip(existing, definitions, strict=True)
        ):
            existing_provider = self._providers.get(manifest.provider_id)
            if existing_provider is not None:
                return RegistrationResult(RegistrationStatus.UNCHANGED, manifest.provider_id, manifest.theme_id)
        theme_id_exists = any(key[0] == manifest.theme_id for key in self._themes)
        if manifest.provider_id in self._providers or theme_id_exists or any(item is not None for item in existing):
            return _rejected(
                ThemeErrorCode.ID_CONFLICT,
                "provider or theme ID conflicts with registered content",
                provider_id,
                theme_id,
            )

        next_providers = dict(self._providers)
        next_themes = dict(self._themes)
        next_providers[manifest.provider_id] = provider
        next_themes.update(zip(keys, definitions, strict=True))
        self._providers = MappingProxyType(next_providers)
        self._themes = MappingProxyType(next_themes)
        return RegistrationResult(RegistrationStatus.REGISTERED, manifest.provider_id, manifest.theme_id)

    def resolve(self, theme_id: str, scheme: ThemeScheme) -> ThemeDefinition:
        try:
            return self._themes[(theme_id, scheme)]
        except (KeyError, TypeError) as exc:
            raise ThemeError(ThemeErrorCode.UNKNOWN, "requested theme is not registered") from exc

    def unregister(self, provider_id: str) -> RegistrationResult:
        provider = self._providers.get(provider_id)
        if provider is None:
            return RegistrationResult(RegistrationStatus.UNCHANGED, provider_id=provider_id)
        try:
            manifest = provider.manifest()
        except Exception:  # noqa: BLE001 - a broken provider still has a registry identity
            manifest = None
        next_providers = dict(self._providers)
        next_themes = {
            key: definition
            for key, definition in self._themes.items()
            if definition.manifest.provider_id != provider_id
        }
        del next_providers[provider_id]
        self._providers = MappingProxyType(next_providers)
        self._themes = MappingProxyType(next_themes)
        return RegistrationResult(
            RegistrationStatus.REGISTERED,
            provider_id=provider_id,
            theme_id=manifest.theme_id if isinstance(manifest, ThemeManifest) else None,
        )

    @property
    def themes(self) -> tuple[ThemeDefinition, ...]:
        return tuple(self._themes[key] for key in sorted(self._themes, key=lambda item: (item[0], item[1].value)))


def _primary_error(issues: tuple[ValidationIssue, ...]) -> ThemeErrorCode:
    for code in (
        ThemeErrorCode.SCHEMA_UNSUPPORTED,
        ThemeErrorCode.ID_CONFLICT,
        ThemeErrorCode.RESOURCE_BUDGET_EXCEEDED,
        ThemeErrorCode.TOKENS_INVALID,
    ):
        if any(issue.code is code for issue in issues):
            return code
    return ThemeErrorCode.TOKENS_INVALID


def _rejected(
    code: ThemeErrorCode,
    message: str,
    provider_id: str | None = None,
    theme_id: str | None = None,
) -> RegistrationResult:
    issue = ValidationIssue(code=code, message=message, location="theme")
    return RegistrationResult(RegistrationStatus.REJECTED, provider_id, theme_id, code, (issue,))
