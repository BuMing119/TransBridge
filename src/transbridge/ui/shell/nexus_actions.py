# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Route desktop Nexus actions independently from ParaTranz synchronization."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from .action_catalog import IntentId
from .intent_router import AvailabilityProvider, IntentRouter

if TYPE_CHECKING:
    from transbridge.ui.coordinators.nexus_coordinator import NexusCoordinator

NEXUS_PAGES = {
    IntentId.NEXUS_MODS: "mods",
    IntentId.NEXUS_RELEASE: "release",
    IntentId.NEXUS_HISTORY: "history",
    IntentId.NEXUS_TRANSLATIONS: "translations",
}

NEXUS_PROJECT_ACTIONS = (IntentId.NEXUS_BIND, IntentId.NEXUS_CHECK, IntentId.NEXUS_SOURCE_UPDATE)


def register_nexus_actions(
    router: IntentRouter,
    *,
    show_page: Callable[[str], None],
    coordinator: Callable[[], "NexusCoordinator"],
    settings: Callable[[], None],
    has_project: AvailabilityProvider,
) -> None:
    # Menus are constructed before the workspace and its per-window coordinator.
    for intent, page in NEXUS_PAGES.items():
        router.register(intent, lambda _payload, key=page: show_page(key))
    router.register(IntentId.SETTINGS_NEXUS, lambda _: settings())
    router.register(IntentId.NEXUS_PACKAGE, lambda _: coordinator().package())
    router.register(IntentId.NEXUS_BIND, lambda _: coordinator().bind_project(), availability=has_project)
    router.register(IntentId.NEXUS_CHECK, lambda _: coordinator().check_project(), availability=has_project)
    router.register(IntentId.NEXUS_SOURCE_UPDATE, lambda _: coordinator().update_source(), availability=has_project)
