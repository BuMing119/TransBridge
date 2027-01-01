# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Compose the desktop assistant with local Nexus reads only."""

from transbridge.application.tools.nexus_status import NexusStatusQuery, StatusGrant
from transbridge.config.nexus import NexusConfig


def build_nexus_status(config: NexusConfig | None, projects) -> NexusStatusQuery | None:
    if config is None:
        return None

    def authorize() -> StatusGrant | None:
        generation = config.generation
        account = config.authorized_account(generation)
        return StatusGrant(account.account_id, generation) if account else None

    def read_cached(account_id: int, project_id: str):
        from transbridge.application.nexus.checks import NexusChecks
        from transbridge.persistence.nexus import ReleaseStore
        from transbridge.persistence.nexus.check_cache import CheckCache

        checks = NexusChecks(projects, catalog=None, cache=CheckCache(), journal=ReleaseStore(), account_id=account_id)
        return checks.run(project_id=project_id, refresh=False)

    return NexusStatusQuery(authorize, read_cached)
