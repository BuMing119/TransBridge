# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from transbridge.application.security import SecretValue

from .contract import CredentialRef, CredentialStorageError, SecretStoreCapability


class UnavailableCredentialStore:
    """Fail-closed store used when the platform has no approved secure backend."""

    @property
    def capability(self) -> SecretStoreCapability:
        return SecretStoreCapability(False, False, reason_code="SECURE_STORE_UNAVAILABLE")

    def get(self, reference: CredentialRef) -> SecretValue | None:
        del reference
        return None

    def set(self, reference: CredentialRef, value: SecretValue) -> None:
        del reference, value
        raise CredentialStorageError("secure credential storage is unavailable")

    def delete(self, reference: CredentialRef) -> None:
        del reference
        raise CredentialStorageError("secure credential storage is unavailable")
