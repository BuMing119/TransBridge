# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compose the desktop's per-operation Nexus services with local storage and revocable clients."""

from __future__ import annotations

from functools import cached_property

from transbridge.application.nexus.contracts import NexusError
from transbridge.application.nexus.release import ReleaseService
from transbridge.application.nexus.release_plan import ReleaseScope
from transbridge.config.nexus import NexusConfig
from transbridge.nexus.mods import NexusCatalog
from transbridge.nexus.publishing import NexusPublisher


class _Connection:
    """Pin one verified identity, deferring credential IO until a worker needs it."""

    def __init__(self, config: NexusConfig, generation: int):
        self._config = config
        self._generation = generation
        self.account = config.account
        if self.account is None or not config.is_current(generation):
            raise NexusError("请先在设置中连接并验证 Nexus Mods 账号。")

    @cached_property
    def _client(self):
        client = self._config.client(generation=self._generation)
        if client.validate().account_id != self.account.account_id:
            raise NexusError("授权与当前账号不一致，请重新连接 Nexus Mods。")
        return client

    def request(self, method, path, **kwargs):
        return self._client.request(method, path, **kwargs)

    def ensure_current(self) -> None:
        self._client.ensure_current()


class NexusServices:
    def __init__(self, use_cases, *, writes_enabled: bool = True):
        self._writes_enabled = writes_enabled
        self.config = use_cases.resolve("nexus_config")
        self.projects = use_cases.resolve("project_catalog")

    def catalog(self, generation: int) -> NexusCatalog:
        connection = _Connection(self.config, generation)
        return NexusCatalog(connection, connection.account)

    def downloader(self, generation: int):
        from transbridge.nexus.downloads import NexusDownloader

        return NexusDownloader(
            _Connection(self.config, generation), is_current=lambda: self.config.is_current(generation)
        )

    def matches_export(self, scope: ReleaseScope) -> bool:
        """Check saved revisions too. Another desktop may have saved while this one was uploading."""
        if not scope.project_id or not scope.translation_version or not scope.source_evidence:
            return False
        evidence = self.projects.nexus_source_evidence(
            scope.project_id,
            scope.translation_version,
            scope.source_ids,
            expected_revision=scope.project_revision,
            expected_variant_revision=scope.variant_revision,
        )
        return (
            evidence == scope.source_evidence
            and self.projects.nexus_scheme_revision(scope.project_id, scope.translation_version, scope.scheme_id)
            == scope.scheme_revision
        )

    @staticmethod
    def journal():
        from transbridge.persistence.nexus import ReleaseStore

        return ReleaseStore()

    @staticmethod
    def drafts():
        from transbridge.persistence.nexus.drafts import DraftStore

        return DraftStore()

    def checks(self, generation: int):
        from transbridge.application.nexus.checks import NexusChecks
        from transbridge.persistence.nexus.check_cache import CheckCache

        account = self.config.account
        if self.config.generation != generation:
            raise NexusError("账号已切换，请重新检查。")
        catalog = self.catalog(generation) if account else None
        return NexusChecks(
            self.projects, catalog, CheckCache(), self.journal(), account.account_id if account else None
        )

    def releases(self, generation: int, is_current) -> ReleaseService:
        connection = _Connection(self.config, generation)
        return ReleaseService(
            account=connection.account,
            catalog=NexusCatalog(connection, connection.account),
            publisher=NexusPublisher(connection, connection.account),
            journal=self.journal(),
            is_current=is_current,
            writes_enabled=self._writes_enabled,
        )
