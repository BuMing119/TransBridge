# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Inline user-language help for the current task context."""

from __future__ import annotations

from dataclasses import dataclass
import unicodedata

from transbridge.ui.shell.action_catalog import IntentId
from transbridge.ui.shell.context_help_topics import HelpSection, build_default_help_topics


def _normalise(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


@dataclass(frozen=True, slots=True)
class ContextHelpTopic:
    topic_id: str
    title: str
    purpose: str
    when_to_use: str
    aliases: tuple[str, ...] = ()
    related_intents: tuple[IntentId, ...] = ()
    section: HelpSection = HelpSection.PROJECTS_FILES
    entry_hint: str = ""
    steps: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    related_topics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.topic_id.strip() or not self.title.strip():
            raise ValueError("help topic ID and title must not be empty")
        if not self.purpose.strip() or not self.when_to_use.strip():
            raise ValueError("help topic must explain purpose and when to use it")


@dataclass(frozen=True, slots=True)
class ContextHelpViewState:
    context_identity: str
    topic: ContextHelpTopic


class ContextHelpCatalog:
    def __init__(self, topics: tuple[ContextHelpTopic, ...]) -> None:
        self._topics = topics
        self._by_id = {topic.topic_id: topic for topic in topics}
        if len(self._by_id) != len(topics):
            raise ValueError("context help topic IDs must be unique")
        for topic in topics:
            for related_id in topic.related_topics:
                if related_id not in self._by_id:
                    raise ValueError(f"help topic {topic.topic_id!r} references unknown topic {related_id!r}")

    def all(self) -> tuple[ContextHelpTopic, ...]:
        return self._topics

    def get(self, topic_id: str) -> ContextHelpTopic:
        return self._by_id[topic_id]

    def for_intent(self, intent_id: IntentId) -> tuple[ContextHelpTopic, ...]:
        return tuple(topic for topic in self._topics if intent_id in topic.related_intents)

    def grouped(
        self,
        topics: tuple[ContextHelpTopic, ...] | None = None,
    ) -> tuple[tuple[HelpSection, tuple[ContextHelpTopic, ...]], ...]:
        source = self._topics if topics is None else topics
        buckets: dict[HelpSection, list[ContextHelpTopic]] = {section: [] for section in HelpSection}
        for topic in source:
            buckets.setdefault(topic.section, []).append(topic)
        return tuple((section, tuple(items)) for section, items in buckets.items() if items)

    def search(self, query: str) -> tuple[ContextHelpTopic, ...]:
        value = _normalise(query)
        if not value:
            return self._topics
        matches: list[tuple[int, int, ContextHelpTopic]] = []
        for stable_rank, topic in enumerate(self._topics):
            candidates = (
                topic.title,
                *topic.aliases,
                topic.purpose,
                topic.when_to_use,
                topic.entry_hint,
                *topic.steps,
                *topic.notes,
                topic.section.value,
            )
            rank = next(
                (
                    candidate_rank
                    for candidate_rank, candidate in enumerate(candidates)
                    if candidate and value in _normalise(candidate)
                ),
                None,
            )
            if rank is not None:
                matches.append((rank, stable_rank, topic))
        matches.sort(key=lambda item: (item[0], item[1]))
        return tuple(item[2] for item in matches)


class ContextHelpController:
    """Owns inline help state only; it has no navigation or task callbacks."""

    def __init__(self, catalog: ContextHelpCatalog) -> None:
        self._catalog = catalog
        self._current: ContextHelpViewState | None = None

    @property
    def current(self) -> ContextHelpViewState | None:
        return self._current

    def all_topics(self) -> tuple[ContextHelpTopic, ...]:
        return self._catalog.all()

    def grouped_topics(self, query: str = "") -> tuple[tuple[HelpSection, tuple[ContextHelpTopic, ...]], ...]:
        return self._catalog.grouped(self._catalog.search(query))

    def topic(self, topic_id: str) -> ContextHelpTopic:
        return self._catalog.get(topic_id)

    def show(self, topic_id: str, *, context_identity: str) -> ContextHelpViewState:
        if not context_identity.strip():
            raise ValueError("context identity must not be empty")
        self._current = ContextHelpViewState(context_identity, self._catalog.get(topic_id))
        return self._current

    def search(self, query: str) -> tuple[ContextHelpTopic, ...]:
        return self._catalog.search(query)

    def show_for_intent(self, intent_id: IntentId, *, context_identity: str) -> ContextHelpViewState:
        topics = self._catalog.for_intent(intent_id)
        if not topics:
            raise KeyError(f"no contextual help for intent: {intent_id.value}")
        return self.show(topics[0].topic_id, context_identity=context_identity)

    def close(self) -> None:
        self._current = None


DEFAULT_CONTEXT_HELP = ContextHelpCatalog(build_default_help_topics(ContextHelpTopic))


__all__ = [
    "ContextHelpCatalog",
    "ContextHelpController",
    "ContextHelpTopic",
    "ContextHelpViewState",
    "DEFAULT_CONTEXT_HELP",
    "HelpSection",
]
