# See LICENSE and NOTICE for TransBridge licensing and attribution terms.
"""Validate local mod task paths without assuming the desktop process's working directory."""

from pathlib import Path

from transbridge.fileops.archive_policy import ArchivePolicy, ArchivePolicyError

from .types import TaskError


def reject_link(path: Path) -> None:
    """Check one component while walking a previously checked directory."""
    if path.is_symlink() or path.is_junction():
        raise TaskError("PATH_LINK", "路径中含有链接，请选择实际文件和目录。")


def absolute_path(value: str | Path) -> Path:
    """Check the path and its existing parents, allowing new output names."""
    path = Path(value)
    if not path.is_absolute() or path.drive.startswith("\\\\") or "\x00" in str(value):
        raise TaskError("PATH_UNSAFE", "请使用本机绝对路径。")
    try:
        # Reuse the Windows component rules for traversal, stream names and reserved devices.
        if len(path.parts) > 1:
            ArchivePolicy.normalize_member_name("/".join(path.parts[1:]))
        for part in reversed((path, *path.parents)):
            reject_link(part)
    except ArchivePolicyError as exc:
        raise TaskError("PATH_UNSAFE", "请检查路径中的上级目录跳转、非法字符或保留文件名。") from exc
    except OSError as exc:
        raise TaskError("PATH_UNSAFE", "无法检查路径，请确认位置和访问权限。") from exc
    return path
