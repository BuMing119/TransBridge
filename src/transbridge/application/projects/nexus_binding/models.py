# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Portable Nexus associations. Credentials and permission grants never belong here."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, fields
import re
from typing import Any

from transbridge.application.nexus.contracts import GAME_DOMAIN, AccountId, FileId, ModId, NexusError, PageId, VersionId
from transbridge.application.nexus.privacy import validate_public_text
from transbridge.persistence.v2.ids import OpaqueId

from ..source_content import source_content_identity


def _positive_id(value: int) -> None:
    if type(value) is not int or value < 1:
        raise ValueError("无法识别 Nexus Mods 页面或账号，请检查账号并重新选择页面。")


def _public(value: str) -> None:
    try:
        validate_public_text(value)
    except NexusError as exc:
        raise ValueError("请移除密钥或带有下载权限的链接后重试。") from exc


def _identifier(value: str) -> None:
    try:
        OpaqueId(value)
    except ValueError as exc:
        raise ValueError("无法识别这项关联，请重新选择。") from exc
    _public(value)


def _page(game_domain: str, page_id: int, mod_id: str) -> None:
    if game_domain != GAME_DOMAIN:
        raise ValueError("请选择《天际特别版》的 Mod 页面。")
    _positive_id(page_id)
    _identifier(mod_id)


def _sources(source_ids: tuple[str, ...]) -> None:
    if not isinstance(source_ids, tuple):
        raise ValueError("无法读取所选的源文件，请重新选择。")
    for source_id in source_ids:
        _identifier(source_id)
    if len(set(source_ids)) != len(source_ids):
        raise ValueError("同一个源文件只能选一次。")


def _version(version_id: str, version: str) -> None:
    _identifier(version_id)
    # Existing version labels may predate the current restrictions for new uploads.
    if not isinstance(version, str) or not version.strip() or not re.fullmatch(r"[\w .+()-]{1,128}", version):
        raise ValueError("无法识别版本号，请重新选择原版文件。")
    _public(version)


@dataclass(frozen=True, slots=True)
class NexusEvidence:
    source_id: str
    namespace: str
    fingerprint: str
    version_id: VersionId
    version: str
    basis: str

    def __post_init__(self) -> None:
        _identifier(self.source_id)
        _version(self.version_id, self.version)
        if not isinstance(self.namespace, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,512}", self.namespace):
            raise ValueError("找不到对应的源文件，请重新关联。")
        _public(self.namespace)
        if not isinstance(self.fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", self.fingerprint):
            raise ValueError("无法确认源文件是否有改动，请保存工程后重试。")
        if self.basis not in ("confirmed", "migration"):
            raise ValueError("无法确认汉化对应的版本，请重新选择。")

    def matches(self, source: Mapping) -> bool:
        return (
            self.source_id == source.get("source_id")
            and self.fingerprint == source.get("fingerprint")
            and self.namespace == source_content_identity(source)
        )


@dataclass(frozen=True, slots=True)
class NexusTrack:
    page_id: PageId
    mod_id: ModId
    file_id: FileId
    source_ids: tuple[str, ...]
    game_domain: str = GAME_DOMAIN
    evidence: tuple[NexusEvidence, ...] = ()

    def __post_init__(self) -> None:
        _page(self.game_domain, self.page_id, self.mod_id)
        _identifier(self.file_id)
        _sources(self.source_ids)
        if not self.source_ids:
            raise ValueError("请至少选择一个要关联的源文件。")
        if not isinstance(self.evidence, tuple) or not all(isinstance(e, NexusEvidence) for e in self.evidence):
            raise ValueError("无法读取上次选择的版本，请重新确认。")
        if self.evidence and (
            tuple(e.source_id for e in self.evidence) != self.source_ids
            or len({(e.version_id, e.version, e.basis) for e in self.evidence}) != 1
        ):
            raise ValueError("请确认所有关联的源文件都来自同一个版本。")


@dataclass(frozen=True, slots=True)
class NexusTarget:
    page_id: PageId
    mod_id: ModId
    file_id: FileId | None
    account_id: AccountId
    source_ids: tuple[str, ...] = ()
    scheme_id: str | None = None
    game_domain: str = GAME_DOMAIN

    def __post_init__(self) -> None:
        _page(self.game_domain, self.page_id, self.mod_id)
        _positive_id(self.account_id)
        _sources(self.source_ids)
        if self.file_id is not None:
            _identifier(self.file_id)
        if self.scheme_id is not None:
            _identifier(self.scheme_id)


@dataclass(frozen=True, slots=True)
class NexusAdaptation:
    """A user-selected upstream revision, without any caller-supplied local fingerprints."""

    page_id: PageId
    mod_id: ModId
    file_id: FileId
    version_id: VersionId
    version: str
    source_ids: tuple[str, ...]
    game_domain: str = GAME_DOMAIN

    def __post_init__(self) -> None:
        NexusTrack(self.page_id, self.mod_id, self.file_id, self.source_ids, self.game_domain)
        _version(self.version_id, self.version)

    def matches(self, track: NexusTrack) -> bool:
        return (
            self.page_id == track.page_id
            and self.mod_id == track.mod_id
            and self.file_id == track.file_id
            and set(self.source_ids) == set(track.source_ids)
        )


def _record(kind, value: Mapping) -> dict:
    if not isinstance(value, Mapping) or set(value) != {field.name for field in fields(kind)}:
        raise ValueError("工程里的 Nexus Mods 关联信息不完整或含有无法识别的内容。")
    return dict(value)


def _array(value) -> list:
    if not isinstance(value, list):
        raise ValueError("无法读取工程里的 Nexus Mods 关联。")
    return value


def _track(item) -> NexusTrack:
    raw = _record(NexusTrack, item)
    raw["source_ids"] = tuple(_array(raw["source_ids"]))
    raw["evidence"] = tuple(NexusEvidence(**_record(NexusEvidence, e)) for e in _array(raw["evidence"]))
    return NexusTrack(**raw)


def _target(item) -> NexusTarget:
    raw = _record(NexusTarget, item)
    raw["source_ids"] = tuple(_array(raw["source_ids"]))
    return NexusTarget(**raw)


@dataclass(frozen=True, slots=True)
class NexusProjectBinding:
    tracks: tuple[NexusTrack, ...] = ()
    targets: tuple[NexusTarget, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.tracks, tuple) or not all(isinstance(t, NexusTrack) for t in self.tracks):
            raise ValueError("无法读取工程关联的原版文件，请重新选择。")
        if not isinstance(self.targets, tuple) or not all(isinstance(t, NexusTarget) for t in self.targets):
            raise ValueError("无法读取工程关联的汉化页面，请重新选择。")
        if len({t.file_id for t in self.tracks}) != len(self.tracks):
            raise ValueError("这个原版文件已关联。请一次选齐对应的源文件。")
        if len({(frozenset(t.source_ids), t.scheme_id) for t in self.targets}) != len(self.targets):
            raise ValueError("同一组源文件和译名方案只能选一个默认发布位置。")
        pages, mods, files = {}, {}, {}
        for item in (*self.tracks, *self.targets):
            if (
                pages.setdefault(item.page_id, item.mod_id) != item.mod_id
                or mods.setdefault(item.mod_id, item.page_id) != item.page_id
                or item.file_id is not None
                and files.setdefault(item.file_id, item.mod_id) != item.mod_id
            ):
                raise ValueError("文件与所选页面不符，请重新选择。")

    def validate_sources(self, sources: Iterable[Mapping]) -> None:
        by_id = {source["source_id"]: source for source in sources}
        if any(s not in by_id for t in (*self.tracks, *self.targets) for s in t.source_ids):
            raise ValueError("工程里找不到已关联的源文件，请重新选择。")
        if any(not e.matches(by_id[e.source_id]) for t in self.tracks for e in t.evidence):
            raise ValueError("源文件已变化，请重新确认汉化对应的版本。")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "tracks": [
                {**asdict(t), "source_ids": list(t.source_ids), "evidence": [asdict(e) for e in t.evidence]}
                for t in self.tracks
            ],
            "targets": [{**asdict(t), "source_ids": list(t.source_ids)} for t in self.targets],
        }

    @classmethod
    def from_mapping(cls, value: Mapping, *, sources: Iterable[Mapping] | None = None) -> NexusProjectBinding:
        if (
            not isinstance(value, Mapping)
            or set(value) != {"schema_version", "tracks", "targets"}
            or type(value["schema_version"]) is not int
            or value["schema_version"] != 1
        ):
            raise ValueError("当前版本无法读取这个工程的 Nexus Mods 关联。")
        binding = cls(
            tuple(_track(t) for t in _array(value["tracks"])),
            tuple(_target(t) for t in _array(value["targets"])),
        )
        if not binding.tracks and not binding.targets:
            raise ValueError("请先选择原版文件或汉化页面。")
        if sources is not None:
            binding.validate_sources(sources)
        return binding
