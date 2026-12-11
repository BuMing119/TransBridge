# See LICENSE and NOTICE for TransBridge licensing and attribution terms.

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..identity import NORMALIZATION_SCHEMA, RelationComponentDigest, canonical_digest
from ..input_capture import BuildInputSnapshot
from .keys import (
    EXTRACTION_KEY_SCHEMA,
    RELATION_COMPONENT_SCHEMA,
    component_variant_digest,
    exact_build_key,
    parse_content_key,
)


class BuildReuseDecision(StrEnum):
    EXACT = "exact"
    INCREMENTAL = "incremental"
    FULL = "full"
    FULL_FALLBACK = "full_fallback"


@dataclass(frozen=True, slots=True)
class RecomputePlan:
    build_key: str
    decision: BuildReuseDecision
    components: tuple[RelationComponentDigest, ...]
    reused_component_ids: tuple[str, ...] = ()
    recomputed_component_ids: tuple[str, ...] = ()
    reused_source_ids: tuple[str, ...] = ()
    reparsed_source_ids: tuple[str, ...] = ()
    reassembled_component_ids: tuple[str, ...] = ()
    reextracted_component_ids: tuple[str, ...] = ()
    diagnostics: tuple[str, ...] = ()

    @property
    def reused_component_count(self) -> int:
        return len(self.reused_component_ids)

    @property
    def recomputed_component_count(self) -> int:
        return len(self.recomputed_component_ids)

    @property
    def reparsed_source_count(self) -> int:
        return len(self.reparsed_source_ids)


class IncrementalBuildPlanner:
    def components(
        self,
        snapshot: BuildInputSnapshot,
        *,
        llm_enabled: bool = False,
    ) -> tuple[RelationComponentDigest, ...]:
        sources = {item.registration.source_id: item for item in snapshot.sources}
        graph = {source_id: set() for source_id in sources}
        for relation in snapshot.relations:
            if relation.from_source_id in graph and relation.to_source_id in graph:
                graph[relation.from_source_id].add(relation.to_source_id)
                graph[relation.to_source_id].add(relation.from_source_id)
        pending = set(graph)
        result: list[RelationComponentDigest] = []
        while pending:
            root = min(pending)
            stack = [root]
            members: set[str] = set()
            while stack:
                current = stack.pop()
                if current in members:
                    continue
                members.add(current)
                stack.extend(sorted(graph[current].difference(members), reverse=True))
            pending.difference_update(members)
            source_ids = tuple(sorted(members))
            relations = tuple(
                sorted(
                    (
                        relation
                        for relation in snapshot.relations
                        if relation.from_source_id in members and relation.to_source_id in members
                    ),
                    key=lambda item: item.relation_id,
                )
            )
            component_id = canonical_digest(source_ids, namespace=RELATION_COMPONENT_SCHEMA)
            digest = canonical_digest(
                {
                    "schema": EXTRACTION_KEY_SCHEMA,
                    "component_id": component_id,
                    "project_id": snapshot.project_id,
                    "variant_id": snapshot.variant_id,
                    "parse_keys": [parse_content_key(sources[source_id]) for source_id in source_ids],
                    "relations": [item.to_dict() for item in relations],
                    "component_variant_digest": component_variant_digest(snapshot, source_ids),
                    "config_digest": snapshot.config_digest,
                    "llm_enabled": llm_enabled,
                    "normalization_schema": NORMALIZATION_SCHEMA,
                    "eligibility_schema": "terminology.eligibility.v1",
                    "deterministic_extractor": "terminology.deterministic-name.v1",
                    "llm_extractor": "terminology.llm-text.v1",
                },
                namespace=EXTRACTION_KEY_SCHEMA,
            )
            result.append(
                RelationComponentDigest(
                    component_id,
                    source_ids,
                    tuple(item.relation_id for item in relations),
                    digest,
                )
            )
        return tuple(sorted(result, key=lambda item: item.component_id))

    def plan(
        self,
        snapshot: BuildInputSnapshot,
        *,
        reusable_component_digests: frozenset[str] = frozenset(),
        llm_enabled: bool = False,
    ) -> RecomputePlan:
        components = self.components(snapshot, llm_enabled=llm_enabled)
        reused = tuple(item.component_id for item in components if item.digest in reusable_component_digests)
        recomputed = tuple(item.component_id for item in components if item.digest not in reusable_component_digests)
        decision = BuildReuseDecision.INCREMENTAL if reused else BuildReuseDecision.FULL
        return RecomputePlan(
            exact_build_key(snapshot, llm_enabled=llm_enabled),
            decision,
            components,
            reused_component_ids=reused,
            recomputed_component_ids=recomputed,
            reassembled_component_ids=recomputed,
            reextracted_component_ids=recomputed,
        )
