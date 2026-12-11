# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

import os
from typing import Any

from transbridge.application.security import SecretRedactor, SecretValue

from .contract import CredentialStore
from .unavailable import UnavailableCredentialStore
from .windows import WindowsCredentialStore


def default_credential_store() -> CredentialStore:
    return WindowsCredentialStore() if os.name == "nt" else UnavailableCredentialStore()


def redact_credential_data(value: Any, *secrets: SecretValue | None) -> Any:
    """Apply shared structural redaction plus exact known-secret canaries."""
    literals = tuple(secret._reveal_for_request() for secret in secrets if secret is not None)
    return SecretRedactor(known_secrets=literals).redact(value)
