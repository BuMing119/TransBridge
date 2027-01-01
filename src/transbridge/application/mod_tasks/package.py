# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Offline packaging of explicitly selected files for the assistant and Codex."""

from dataclasses import dataclass
from pathlib import Path

from transbridge.application.mod_package import (
    ArchiveCancelledError,
    PackageError,
    PackageManifest,
    PackageMember,
    build_package,
    dsd_member,
)
from transbridge.application.mod_package.validation import PLUGIN_SUFFIXES
from transbridge.application.nexus.privacy import safe_detail
from transbridge.parser.localized_resources import STRINGS_SUFFIXES

from .types import Action, Result, TaskError

_TEXT = {"type": "string", "minLength": 1}
ACTIONS = {
    "nexus.preview_package": Action(
        "Preview the translation package under the game's Data directory offline. In paths, list individual "
        "exported files by absolute path, including any required Strings or BSA files. For DSD JSON, set "
        "plugin_name to the plugin that loads the patch (e.g. Demo.esp). For existing ZIP, 7z or FOMOD "
        "packages, go directly to nexus.preview_release.",
        {
            "paths": {"type": "array", "items": _TEXT, "minItems": 1, "uniqueItems": True},
            "plugin_name": _TEXT,
        },
        ("paths",),
        write=False,
        inputs=("paths",),
    ),
    "nexus.package": Action(
        "Build a package offline using a nexus.preview_package task ID and an absolute .zip or .7z output_path. "
        "Set overwrite only if the user explicitly requests replacement. Nothing is uploaded.",
        {"preview_task_id": _TEXT, "output_path": _TEXT, "overwrite": {"type": "boolean"}},
        ("preview_task_id", "output_path"),
        outputs=("output_path",),
    ),
}


@dataclass(frozen=True, slots=True)
class _Archive:
    path: str
    sha256: str


def packaged_archive(run, task_id: str) -> tuple[str, str]:
    archive = run.previous(task_id, "nexus.package").private
    if not isinstance(archive, _Archive):
        raise TaskError("PACKAGE_REQUIRED", "请提供已成功生成汉化包的任务编号。")
    # Manually selected files have no export evidence linking them to the active project.
    return archive.path, archive.sha256


def _member(path: Path, plugin_name: str) -> PackageMember:
    suffix = path.suffix.casefold()
    if suffix == ".json":
        return dsd_member(path, plugin_name)
    if suffix in STRINGS_SUFFIXES:
        return PackageMember(path, f"Strings/{path.name}", kind="strings")
    if suffix in PLUGIN_SUFFIXES or suffix == ".bsa":
        return PackageMember(path, path.name, kind="bsa" if suffix == ".bsa" else "plugin")
    raise PackageError("请逐项选择已导出的插件、Strings、BSA 或 DSD JSON 文件，不能直接打包目录或压缩包。")


def _preview(run, paths: list[str], plugin_name: str = "") -> Result:
    run.progress("正在检查已选汉化文件和配套资源")
    members = []
    for location in paths:
        run.check()
        path = Path(location)
        if not path.is_absolute():
            raise PackageError("请提供已导出文件的绝对路径。")
        members.append(_member(path, plugin_name))
    manifest = PackageManifest(tuple(members))
    run.check()
    return Result(
        {
            "members": [item.relative_path for item in manifest.members],
            "size_bytes": sum(item.size_bytes for item in manifest.fingerprints),
        },
        manifest,
    )


def _build(run, preview_task_id: str, output_path: str, overwrite: bool = False) -> Result:
    manifest = run.previous(preview_task_id, "nexus.preview_package").private
    if not isinstance(manifest, PackageManifest):
        raise TaskError("PACKAGE_PREVIEW_REQUIRED", "请先预览要打包的汉化文件。")
    target = Path(output_path)
    if not target.is_absolute():
        raise PackageError("请提供要保存的 ZIP 或 7z 文件的绝对路径。")
    run.check()
    verified = []
    build_package(
        manifest,
        target,
        overwrite=overwrite,
        cancellation=run.cancelled,
        progress=lambda done, total: run.progress(f"正在打包汉化文件（{done}/{total}）"),
        on_verified=verified.append,
    )
    return Result({"output_path": str(target), "file_count": len(manifest.members)}, _Archive(str(target), verified[0]))


def execute(run, action: str, params: dict) -> Result:
    try:
        if action == "nexus.preview_package":
            return _preview(run, **params)
        if action == "nexus.package":
            return _build(run, **params)
        raise TaskError("UNKNOWN_ACTION", "找不到这个打包操作。")
    except ArchiveCancelledError as exc:
        run.check()
        raise TaskError("CANCELLED", "已取消打包，原文件未改动。") from exc
    except PackageError as exc:
        raise TaskError("PACKAGE_INVALID", safe_detail(str(exc))) from exc
    except OSError as exc:
        raise TaskError("PACKAGE_IO", "无法读写汉化文件，请检查文件位置、权限及剩余磁盘空间。") from exc
