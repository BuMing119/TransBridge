# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""ParaTranz credential capabilities and Windows secure-store adapter.

The configuration file stores only :class:`CredentialRef`; secret material is
kept in the process for as little time as the legacy facade permits and is
never included in object representations or diagnostics.
"""

from transbridge.application.security import SecretValue

from .contract import CredentialRef, CredentialStorageError, CredentialStore, SecretStoreCapability
from .environment import EnvironmentCredentialProvider
from .provider import default_credential_store, redact_credential_data
from .unavailable import UnavailableCredentialStore
from .windows import WindowsCredentialStore

__all__ = [
    "CredentialStorageError",
    "CredentialRef",
    "SecretStoreCapability",
    "CredentialStore",
    "EnvironmentCredentialProvider",
    "UnavailableCredentialStore",
    "WindowsCredentialStore",
    "default_credential_store",
    "redact_credential_data",
    "SecretValue",
]
