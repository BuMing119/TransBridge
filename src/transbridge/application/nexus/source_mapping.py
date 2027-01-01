# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Find selected project inputs in a mod archive without installing the mod."""

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from uuid import uuid4

from transbridge.application.io.catalog import filename_format_hints
from transbridge.application.io.contracts import FormatId
from transbridge.application.io.plugin_localized_sources import localized_plugin_header
from transbridge.application.projects.source_input_candidates import InputNeed, match_input_candidates
from transbridge.application.projects.source_update_models import SourceUpdateTarget
from transbridge.fileops.archive import ArchiveCancelledError, ArchiveExtractionError, ArchiveExtractor
from transbridge.parser.localized_resources import BASE_GAME_PLUGINS, STRINGS_SUFFIXES

from .contracts import FileVersion, NexusError


@dataclass(frozen=True, slots=True)
class SourceCandidate:
    source_id: str
    path: str
    relative_path: str
    resources: tuple[str, ...]
    issue: str = ""
    file_stats: tuple[tuple[int, ...], ...] = ()


@dataclass(frozen=True, slots=True)
class SourceMapping:
    directory: Path
    candidates: tuple[SourceCandidate, ...]
    missing: tuple[str, ...]
    ambiguous: tuple[str, ...]

    def confirm(self, choices: Mapping[str, str], *, version_confirmed: bool) -> tuple[tuple[str, str], ...]:
        """Only explicit one-to-one choices may be passed to prepare_batch."""
        if not version_confirmed:
            raise NexusError("请先确认压缩包的版本和各个源文件是否选对。")
        if self.missing:
            raise NexusError("压缩包缺少源文件或配套的 Strings、BSA 文件，请检查安装选项。")
        if not choices or choices.keys() != {item.source_id for item in self.candidates}:
            raise NexusError("请为每个源文件选择对应的新版文件。")
        if len(set(choices.values())) != len(choices):
            raise NexusError("同一个新版文件只能选一次。")
        approved = {(item.source_id, item.path): item for item in self.candidates}
        for pair in choices.items():
            candidate = approved.get(pair)
            if candidate is None:
                raise NexusError("新版文件与工程里的源文件不匹配，请重新选择原版压缩包。")
            if candidate.issue:
                raise NexusError(candidate.issue)
            members = (candidate.relative_path, *candidate.resources)
            if _file_stats(self.directory, members) != candidate.file_stats:
                raise NexusError("解压后的文件已变化，请重新选择原版压缩包。")
        return tuple(choices.items())


def _file_stats(root: Path, members: tuple[str, ...]) -> tuple[tuple[int, ...], ...]:
    # Reject changes while the pairing dialog is open. The project update service
    # subsequently parses and compares the complete inputs at preview and commit.
    result = []
    for member in members:
        path = root / member
        try:
            if not path.is_file() or path.resolve(strict=True) != path:
                raise NexusError("解压后的文件缺失或已被替换，请重新选择原版压缩包。")
            stat = path.stat()
        except (OSError, RuntimeError) as exc:
            raise NexusError("无法读取解压后的文件，请重新选择原版压缩包。") from exc
        result.append((stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
    return tuple(result)


@dataclass(frozen=True, slots=True)
class _Cancellation:
    is_cancelled: Callable[[], bool]


def _match_members(names: tuple[str, ...], sources: tuple[SourceUpdateTarget, ...]) -> dict[str, tuple[str, ...]]:
    needs = tuple(
        InputNeed(item.source_id, PureWindowsPath(item.location or item.label).name, 0, False) for item in sources
    )
    matched = match_input_candidates(needs, names)
    return {
        item.source_id: tuple(
            name
            for name in matched[item.source_id]
            if item.format_id in filename_format_hints(PurePosixPath(name).suffix)
        )
        for item in sources
    }


def _plugin_resources(names: tuple[str, ...], plugins: set[str]) -> dict[str, tuple[str, ...]]:
    # Keep each FOMOD option's own data root. A file under another option is never a companion.
    by_path = {name.casefold(): name for name in names}
    strings = defaultdict(list)
    for name in names:
        member = PurePosixPath(name.casefold())
        if member.parent.name == "strings" and member.suffix in STRINGS_SUFFIXES:
            stem, _, language = member.stem.rpartition("_")
            if stem and language:
                strings[(member.parent.parent, stem)].append(name)
    result = {}
    for name in plugins:
        plugin = PurePosixPath(name.casefold())
        bsa_name = "skyrim - interface.bsa" if plugin.stem in BASE_GAME_PLUGINS else plugin.stem + ".bsa"
        bsa = by_path.get((plugin.parent / bsa_name).as_posix())
        loose = strings[(plugin.parent, plugin.stem)]
        result[name] = (*loose, bsa) if bsa else tuple(loose)
    return result


def _candidate_issue(path: Path, resources: tuple[str, ...]) -> str:
    with path.open("rb") as source:
        header = source.read(12)
    if not header:
        return f"{path.name} 是空文件，请检查原版压缩包。"
    if header.startswith(b"TES4") and localized_plugin_header(header) and not resources:
        return f"{path.name} 缺少配套的 Strings 或 BSA 文件，请检查安装选项。"
    return ""


def _summarize(directory: Path, candidates: tuple[SourceCandidate, ...], source_ids: tuple[str, ...]) -> SourceMapping:
    usable = Counter(item.source_id for item in candidates if not item.issue)
    missing = tuple(key for key in source_ids if not usable[key])
    counts = Counter(item.source_id for item in candidates)
    shared = Counter(item.path for item in candidates)
    ambiguous = tuple(
        dict.fromkeys(item.source_id for item in candidates if counts[item.source_id] > 1 or shared[item.path] > 1)
    )
    return SourceMapping(directory, candidates, missing, ambiguous)


def extract_sources(
    archive: str | Path,
    directory: str | Path,
    sources: tuple[SourceUpdateTarget, ...],
    *,
    version: FileVersion | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int, int], None] | None = None,
) -> SourceMapping:
    """Extract candidates only, into a new permanent folder below the user's selected directory."""
    ids = tuple(item.source_id for item in sources)
    if not ids or not all(ids) or len(set(ids)) != len(ids):
        raise NexusError("请检查工程关联的源文件，确保没有遗漏或重复。")
    if not directory or not archive:
        raise NexusError("请选择原版压缩包和保存新版文件的文件夹。")
    if cancelled():
        raise NexusError("已取消检查。")
    try:
        if version and version.size_in_bytes is not None and Path(archive).stat().st_size != version.size_in_bytes:
            raise NexusError("压缩包大小与所选版本不符，请重新选择原版压缩包。")
        extractor = ArchiveExtractor()
        manifest = extractor.inspect(archive)
        names = tuple(member.name for member in manifest.files)
        matches = _match_members(names, sources)
        plugins = {
            name for item in sources if item.format_id == FormatId.PLUGIN_SSE for name in matches[item.source_id]
        }
        resources = _plugin_resources(names, plugins)
        selected = {name for group in (*matches.values(), *resources.values()) for name in group}
        parent = Path(directory).resolve()
        if not selected:
            return _summarize(parent, (), ids)
        parent.mkdir(parents=True, exist_ok=True)
        # The archive extractor adds its own staging prefix. Leave room for nested paths on Windows.
        directory = parent / f"Nexus-{uuid4().hex[:12]}"
        with TemporaryDirectory(prefix="n", dir=parent) as temporary:
            staged = Path(temporary) / "s"
            result = extractor.extract(
                archive, staged, files=selected, progress=progress, cancellation=_Cancellation(cancelled)
            )
            if result.manifest != manifest or result.extracted_count != len(selected):
                raise NexusError("解压时压缩包已变化，请重新选择。")
            candidates = []
            for key, group in matches.items():
                for name in group:
                    if cancelled():
                        raise ArchiveCancelledError()
                    companions = resources.get(name, ())
                    candidates.append(
                        SourceCandidate(
                            key,
                            str(directory / name),
                            name,
                            companions,
                            _candidate_issue(staged / name, companions),
                            _file_stats(staged, (name, *companions)),
                        )
                    )
            if cancelled():
                raise ArchiveCancelledError()
            staged.rename(directory)
        return _summarize(directory, tuple(candidates), ids)
    except ArchiveCancelledError as exc:
        raise NexusError("已取消检查。") from exc
    except (ValueError, ArchiveExtractionError) as exc:
        raise NexusError("无法安全解压。请检查压缩包是否损坏，以及工具是否支持该格式。") from exc
    except OSError as exc:
        raise NexusError("无法读取压缩包或保存源文件，请检查文件夹权限和磁盘空间。") from exc
