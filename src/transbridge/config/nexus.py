# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Own the Nexus account, independent secure credentials and local package preferences."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
import logging
from threading import RLock
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from transbridge.application.nexus.contracts import AccountId, NexusAccount, NexusError
from transbridge.application.nexus.privacy import validate_public_text

from .paratranz_credentials import CredentialRef, CredentialStorageError, SecretValue
from .repository import ConfigRepository, ConfigRepositoryError, ConfigSection

if TYPE_CHECKING:
    from transbridge.nexus.client import NexusClient

_SERVICE = "TransBridge.NexusMods"
_STALE = "Nexus Mods 账号已变更，请重新打开设置。"
_UNAVAILABLE = "无法使用系统凭据管理器，请检查访问权限后重试。"
_REGISTRATION_REQUIRED = "TransBridge 尚未完成应用注册，暂时无法连接 Nexus Mods。"
_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class NexusPreferences:
    download_dir: str = ""
    output_dir: str = ""
    archive_format: str = "zip"
    archive_previous: bool = False
    sync_version: bool = False

    def __post_init__(self) -> None:
        if self.archive_format not in ("zip", "7z"):
            raise ValueError("请选择 ZIP 或 7z 格式。")
        for path in (self.output_dir, self.download_dir):
            if any(char in path for char in "\n\r\x00") or "://" in path:
                raise ValueError("请选择本机文件夹。")
            try:
                validate_public_text(path)
            except NexusError as exc:
                raise ValueError("请选择文件夹，不要粘贴密钥或下载链接。") from exc


@dataclass(frozen=True, slots=True)
class VerifiedConnection:
    """A validation receipt. The secret never passes through a settings snapshot."""

    account: NexusAccount
    generation: int
    secret: SecretValue = field(repr=False)


@dataclass(frozen=True, slots=True)
class _Settings:
    account: NexusAccount | None = None
    reference: CredentialRef | None = None
    generation: int = 0
    preferences: NexusPreferences = NexusPreferences()

    @classmethod
    def read(cls, section: ConfigSection) -> _Settings:
        account = reference = None
        generation = int(section.get("generation") or 0)
        if target := section.get("credential_ref"):
            # Never resolve a reference belonging to another provider.
            identity = target.removeprefix(f"{_SERVICE}:")
            reference = CredentialRef(_SERVICE, UUID(hex=identity).hex)
            account_id = int(section.get("account_id") or 0)
            name = section.get("name") or ""
            if reference.target_name != target or account_id <= 0 or not name.strip() or generation <= 0:
                raise ValueError("Nexus Mods 账号信息不完整。")
            account = NexusAccount(AccountId(account_id), name)
        preferences = NexusPreferences(
            download_dir=section.get("download_dir") or "",
            output_dir=section.get("output_dir") or "",
            archive_format=section.get("archive_format") or "zip",
            archive_previous=section.get("archive_previous") == "true",
            sync_version=section.get("sync_version") == "true",
        )
        return cls(account, reference, generation, preferences)

    def values(self) -> dict[str, object]:
        return {
            **asdict(self.preferences),
            "generation": self.generation,
            "account_id": self.account.account_id if self.account else None,
            "name": self.account.name if self.account else None,
            "credential_ref": self.reference.target_name if self.reference else None,
        }


class NexusConfig:
    """A runtime-scoped connection shared by windows, with no network access at startup."""

    def __init__(
        self, repository: ConfigRepository, *, client_factory: Callable[..., NexusClient], personal_testing: bool = True
    ) -> None:
        self._repository = repository
        self._factory = client_factory
        self._personal_testing = personal_testing
        self._store = repository.credential_store
        self._lock = RLock()
        self._listeners: list[Callable[[], None]] = []
        self._settings: _Settings | None = None
        self._revoked: int | None = None
        self.load_error = ""

    @property
    def _current(self) -> _Settings:
        with self._lock:
            if self._settings is None:
                self._settings = self._load()
            return self._settings

    def _load(self) -> _Settings:
        try:
            current = _Settings.read(self._repository.load().section("nexus"))
        except (ConfigRepositoryError, OSError, ValueError):
            self.load_error = "无法读取 Nexus Mods 设置，请检查配置文件。"
            return _Settings()
        self.load_error = ""
        return current

    def refresh(self) -> None:
        """Pick up another process's committed settings when reopening the editor."""
        with self._lock:
            previous = self._settings
            self._settings = current = self._load()
        if previous is not None and previous.reference != current.reference:
            self._notify_account_change()

    @property
    def account(self) -> NexusAccount | None:
        return self._current.account

    @property
    def preferences(self) -> NexusPreferences:
        return self._current.preferences

    @property
    def generation(self) -> int:
        return self._current.generation

    def is_current(self, generation: int) -> bool:
        return self.generation == generation and not self.load_error

    @property
    def connection_restriction(self) -> str:
        return "" if self._personal_testing else _REGISTRATION_REQUIRED

    def _require_connection(self) -> None:
        if self.connection_restriction:
            raise NexusError(self.connection_restriction)

    def subscribe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Notify account switches only. Preference changes should not reset an open release draft."""
        self._listeners.append(callback)

        def unsubscribe() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return unsubscribe

    def _notify_account_change(self) -> None:
        for callback in tuple(self._listeners):
            try:
                callback()
            except Exception as exc:
                _logger.warning("Nexus Mods 连接已更改，但无法刷新窗口 (%s)。", type(exc).__name__)

    def _active(self, generation: int) -> bool:
        """Check the persisted generation too, so another process can revoke a running client."""
        if not self.is_current(generation):
            return False
        try:
            current = self._current
            persisted = self._repository.load().section("nexus")
            return (
                int(persisted.get("generation") or 0) == generation
                and persisted.get("credential_ref") == (current.reference.target_name if current.reference else None)
                and persisted.get("account_id") == (str(current.account.account_id) if current.account else None)
                and self.is_current(generation)
            )
        except (ConfigRepositoryError, OSError, ValueError) as exc:
            raise NexusError("无法读取 Nexus Mods 账号，请重新打开设置。") from exc

    def _credential(self, generation: int) -> SecretValue:
        self._require_connection()
        current = self._current
        if not self.is_current(generation):
            raise NexusError(_STALE)
        if self._revoked == generation:
            raise NexusError("密钥已失效，请换用新密钥连接账号。", status=401)
        if current.reference is None:
            raise NexusError("请到「设置 → Nexus Mods」连接账号。")
        try:
            secret = self._store.get(current.reference)
        except (CredentialStorageError, OSError) as exc:
            raise NexusError(_UNAVAILABLE) from exc
        if secret is None:
            raise NexusError("这台电脑上找不到密钥，请重新连接账号。")
        return secret

    def client(self, *, generation: int | None = None) -> NexusClient:
        """Issue a client that rechecks this connection before each request."""
        expected = self.generation if generation is None else generation
        secret = self._credential(expected)
        return self._saved_client(secret, expected)

    def authorized_account(self, generation: int) -> NexusAccount | None:
        """Check local read access without constructing a client or contacting Nexus."""
        try:
            current = self._current
            self._credential(generation)
            if self._active(generation) and self._revoked != generation:
                return current.account
        except NexusError:
            # Missing or inaccessible authorization grants no read access.
            return None
        return None

    def _saved_client(self, secret: SecretValue, generation: int) -> NexusClient:
        def revoke() -> None:
            with self._lock:
                if self.is_current(generation):
                    self._revoked = generation

        return self._factory(
            secret._reveal_for_request(),
            is_current=lambda: self._revoked != generation and self._active(generation),
            on_unauthorized=revoke,
        )

    def verify(self, api_key: str = "", *, generation: int) -> VerifiedConnection:
        """Run in a worker. Verification alone does not save or switch the active account."""
        self._require_connection()
        if not self._active(generation):
            raise NexusError(_STALE)
        secret = SecretValue(api_key) if api_key else self._credential(generation)
        client = (
            self._factory(secret._reveal_for_request(), is_current=lambda: self._active(generation))
            if api_key
            else self._saved_client(secret, generation)
        )
        account = client.validate()
        validate_public_text(account.name)
        if not self._active(generation):
            raise NexusError(_STALE)
        if not api_key and self.account and account.account_id != self.account.account_id:
            raise NexusError("密钥属于另一个账号，请检查后重新验证。")
        return VerifiedConnection(account, generation, secret)

    def apply(
        self,
        preferences: NexusPreferences,
        *,
        generation: int,
        verified: VerifiedConnection | None = None,
        disconnect: bool = False,
    ) -> str:
        """Persist the new reference only after secure storage succeeds. Return a cleanup warning, if any."""
        with self._lock:
            if not self.is_current(generation) or (verified and verified.generation != generation):
                raise NexusError(_STALE)
            previous = self._current
            account, reference = previous.account, previous.reference
            if disconnect:
                account, reference = None, None
            elif verified:
                self._require_connection()
                account, reference = verified.account, CredentialRef(_SERVICE, uuid4().hex)
            generation += int(reference != previous.reference)
            candidate = _Settings(account, reference, generation, preferences)
            if candidate == previous:
                return ""
            try:
                snapshot = self._repository.load()
                if _Settings.read(snapshot.section("nexus")) != previous:
                    raise NexusError(_STALE)
                self._commit(snapshot.revision, candidate, None if disconnect else verified)
            except (ConfigRepositoryError, ValueError, OSError) as exc:
                raise NexusError("无法保存 Nexus Mods 设置，请检查文件权限后重试。") from exc
            self._settings = candidate
        warning = ""
        if previous.reference and previous.reference != reference:
            try:
                self._store.delete(previous.reference)
            except (CredentialStorageError, OSError):
                warning = f"旧密钥已停用。请在系统凭据管理器中删除 {previous.reference.target_name}。"
        if previous.reference != reference:
            self._notify_account_change()
        return warning

    def _commit(self, revision: int, candidate: _Settings, verified: VerifiedConnection | None) -> None:
        reference = candidate.reference
        if verified and reference:
            if not self._store.capability.writable:
                raise NexusError(_UNAVAILABLE)
            try:
                self._store.set(reference, verified.secret)
            except (CredentialStorageError, OSError) as exc:
                raise NexusError(_UNAVAILABLE) from exc
        try:
            if verified and reference:
                try:
                    stored = self._store.get(reference)
                except (CredentialStorageError, OSError) as exc:
                    raise NexusError(_UNAVAILABLE) from exc
                if stored is None or stored._reveal_for_request() != verified.secret._reveal_for_request():
                    raise NexusError("密钥未能安全保存，请检查系统凭据管理器。")
            self._repository.update_sections({"nexus": candidate.values()}, expected_revision=revision)
        except Exception:
            if verified and reference:
                try:
                    self._store.delete(reference)
                except (CredentialStorageError, OSError) as exc:
                    raise NexusError(f"保存失败。请在系统凭据管理器中删除 {reference.target_name}。") from exc
            raise
