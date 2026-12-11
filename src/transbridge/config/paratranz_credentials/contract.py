# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from transbridge.application.security import SecretValue


class CredentialStorageError(RuntimeError):
    """A secure credential operation failed without exposing secret material."""


@dataclass(frozen=True, slots=True)
class CredentialRef:
    service: str = "TransBridge.ParaTranz"
    account: str = "default"

    def __post_init__(self) -> None:
        if not self.service.strip() or not self.account.strip():
            raise ValueError("credential reference fields must not be empty")

    @property
    def target_name(self) -> str:
        return f"{self.service}:{self.account}"


@dataclass(frozen=True, slots=True)
class SecretStoreCapability:
    available: bool
    writable: bool
    degraded: bool = False
    reason_code: str | None = None


class CredentialStore(Protocol):
    @property
    def capability(self) -> SecretStoreCapability: ...

    def get(self, reference: CredentialRef) -> SecretValue | None: ...

    def set(self, reference: CredentialRef, value: SecretValue) -> None: ...

    def delete(self, reference: CredentialRef) -> None: ...
