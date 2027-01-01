# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Reconcile saved file chains with a candidate Project in the caller's transaction."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from transbridge.persistence.v2.models import ProjectDto

from ..source_content import authoritative_baseline_sources, source_content_identity
from .models import NexusAdaptation, NexusEvidence, NexusProjectBinding, NexusTrack


def binding_sources(data: Mapping) -> tuple[dict, ...]:
    return authoritative_baseline_sources(tuple(data.get("sources", ())), tuple(data.get("source_relations", ())))


def _remote(data: Mapping) -> Mapping:
    remote = data.get("remote_bindings", {})
    if not isinstance(remote, Mapping):
        raise ValueError("无法读取工程已保存的关联。")
    return remote


def project_nexus_binding(project: ProjectDto) -> NexusProjectBinding | None:
    data = project.envelope.data
    remote = _remote(data)
    if "nexus" not in remote:
        return None
    return NexusProjectBinding.from_mapping(remote["nexus"], sources=binding_sources(data))


def with_binding(data: dict, binding: NexusProjectBinding | None) -> dict:
    result = data.copy()
    remote = dict(_remote(data))
    if binding is None or not (binding.targets or binding.tracks):
        remote.pop("nexus", None)
    else:
        binding.validate_sources(binding_sources(data))
        remote["nexus"] = binding.to_dict()
    if remote:
        result["remote_bindings"] = remote
    else:
        result.pop("remote_bindings", None)
    return result


def with_evidence(
    binding: NexusProjectBinding, sources: tuple[dict, ...], adaptation: NexusAdaptation, *, basis: str
) -> NexusProjectBinding:
    track = next((t for t in binding.tracks if adaptation.matches(t)), None)
    if track is None:
        raise ValueError("所选文件与工程关联的原版不符，请重新选择。")
    by_id = {source["source_id"]: source for source in sources}
    if not by_id.keys() >= set(track.source_ids):
        raise ValueError("工程里找不到已关联的源文件，请重新选择。")
    evidence = tuple(
        NexusEvidence(
            source_id,
            source_content_identity(by_id[source_id]) or "",
            by_id[source_id].get("fingerprint") or "",
            adaptation.version_id,
            adaptation.version,
            basis,
        )
        for source_id in track.source_ids
    )
    updated = replace(track, evidence=evidence)
    return replace(binding, tracks=tuple(updated if t == track else t for t in binding.tracks))


def reconcile_nexus_sources(
    data: dict,
    adaptation: NexusAdaptation | None = None,
    *,
    changed_source_ids: tuple[str, ...] = (),
) -> dict:
    """Invalidate a whole pack on partial changes. Never narrow an existing publication target."""
    remote = _remote(data)
    if "nexus" not in remote:
        if adaptation is not None:
            raise ValueError("请先将这个原版文件关联到工程。")
        return data
    binding = NexusProjectBinding.from_mapping(remote["nexus"])
    changed = set(changed_source_ids)
    sources = binding_sources(data)
    by_id = {source["source_id"]: source for source in sources}
    if adaptation is not None and (
        changed != set(adaptation.source_ids) or not any(adaptation.matches(t) for t in binding.tracks)
    ):
        raise ValueError("请一起更新这个原版对应的所有源文件。")
    tracks: list[NexusTrack] = []
    for track in binding.tracks:
        remaining = tuple(s for s in track.source_ids if s in by_id)
        if not remaining:
            continue
        if (
            remaining != track.source_ids
            or changed.intersection(remaining)
            or any(not e.matches(by_id[e.source_id]) for e in track.evidence)
        ):
            track = replace(track, source_ids=remaining, evidence=())
        tracks.append(track)
    targets = tuple(t for t in binding.targets if by_id.keys() >= set(t.source_ids))
    updated = NexusProjectBinding(tuple(tracks), targets)
    if adaptation is not None:
        updated = with_evidence(updated, sources, adaptation, basis="migration")
    return with_binding(data, updated)
