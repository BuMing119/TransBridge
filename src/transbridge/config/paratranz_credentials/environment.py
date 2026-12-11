# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from collections.abc import Mapping
import os

from transbridge.application.security import SecretValue

from .contract import CredentialRef, SecretStoreCapability


class EnvironmentCredentialProvider:
    """Read-only, headless credential override."""

    def __init__(
        self,
        environment: Mapping[str, str] | None = None,
        variable: str = "TRANSBRIDGE_PARATRANZ_TOKEN",
    ) -> None:
        self._environment = os.environ if environment is None else environment
        self.variable = variable

    @property
    def capability(self) -> SecretStoreCapability:
        return SecretStoreCapability(available=self.get(CredentialRef()) is not None, writable=False)

    def get(self, reference: CredentialRef) -> SecretValue | None:
        del reference
        value = self._environment.get(self.variable, "").strip()
        return SecretValue(value) if value else None
